"""Silver Key Dumper - Read-only AES key extractor GUI for personal Silver Palace research."""

from __future__ import annotations

import argparse
import ctypes
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Optional

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = None  # type: ignore[assignment]
    ImageTk = None  # type: ignore[assignment]

from silver_dumper.git_publisher import (
    PublishResult,
    load_local_config,
    publish_keychain_outputs,
    save_local_config_if_exists,
)

from silver_dumper.ue_crypto import (
    ZERO_GUID,
    discover_pak_files,
    find_reference_utoc,
    parse_keychain_dump,
    parse_utoc,
    read_game_build,
    resolve_game_root,
    verify_all_archives,
    write_outputs,
)
from silver_dumper.winmem import (
    ProcessReader,
    find_processes,
    get_process_exe_path,
    is_admin,
    relaunch_as_admin,
    resolve_game_dir_from_exe,
)

TARGET_PROCESS = "SilverPalaceClient-Win64-Shipping.exe"


def _find_default_game_dir() -> str:
    """Probe common Windows install locations for Silver Palace."""
    candidates = [
        r"Program Files\SilverPalaceLauncherGlobal\Silver Palace",
        r"SilverPalaceLauncherGlobal\Silver Palace",
        r"Games\Silver Palace",
        r"Silver Palace",
    ]
    for drive in ("C:", "D:", "E:", "F:", "G:"):
        for rel in candidates:
            path = os.path.join(drive + os.sep, rel)
            if os.path.isdir(os.path.join(path, "SilverPalace", "Content", "Paks")):
                return path
    return ""

DISCLAIMER_TEXT = "I own this game and use these keys only for personal research/modding."
ABOUT_LEGAL_TEXT = (
    "Silver Key Dumper - Personal Research Build\n\n"
    "• Personal research & interoperability only (FModel asset inspection).\n"
    "• Strictly READ-ONLY: uses OpenProcess(PROCESS_VM_READ) and ReadProcessMemory\n"
    "  on your own locally running Silver Palace client with Administrator consent.\n"
    "• No DLL injection, no hooks, no binary patching, no kernel drivers,\n"
    "  no anti-cheat (ACE) bypass, and no network interaction.\n"
    "• Exports only verified AES key lists (JSON/TXT) to the chosen output folder.\n"
    "  Never extracts or redistributes game assets.\n\n"
    "Note: ACE anti-cheat is active on the game client. Even read-only memory\n"
    "access carries account/HWID risk under the game's Terms of Service."
)

# Dark-slate + Gratia gold palette
C_BG = "#0E131D"
C_CARD = "#151C2B"
C_CARD_ALT = "#1B2436"
C_BORDER = "#26324A"
C_INPUT = "#0B0F17"
C_TEXT = "#EBF0F8"
C_MUTED = "#8D9BB3"
C_GOLD = "#E5B85C"
C_GOLD_HOVER = "#F2CA74"
C_GOLD_TEXT = "#0E131D"
C_BTN = "#1F2A40"
C_BTN_HOVER = "#2A3956"
C_OK_BG = "#122B20"
C_OK_FG = "#4ADE80"
C_OK_BD = "#1E4B35"
C_ERR_BG = "#2D1418"
C_ERR_FG = "#F87171"
C_ERR_BD = "#5C2229"
C_INFO_BG = "#182235"
C_INFO_FG = "#93C5FD"
C_INFO_BD = "#2B3D5E"


def _default_output_dir() -> str:
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        if os.path.basename(exe_dir).lower() == "dist":
            return os.path.join(os.path.dirname(exe_dir), "keydumper-out")
        return os.path.join(exe_dir, "keydumper-out")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "keydumper-out")


def _resource_path(rel_path: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_path)


def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _enable_dark_titlebar(window: tk.Misc) -> None:
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        val = ctypes.c_int(1)
        # DWMWA_USE_IMMERSIVE_DARK_MODE (20 on Win11 / Win10 20H1+, 19 on older Win10)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
            )
    except Exception:
        pass


class FlatButton(tk.Button):
    """Dark-theme flat button with subtle hover state and disabled styling."""

    def __init__(
        self,
        master: tk.Misc,
        text: str,
        command,
        variant: str = "secondary",
        width: Optional[int] = None,
        padx: int = 12,
        pady: int = 5,
        state: str = tk.NORMAL,
    ) -> None:
        self._variant = variant
        if variant == "primary":
            self._bg = C_GOLD
            self._hover = C_GOLD_HOVER
            self._fg = C_GOLD_TEXT
            self._disabled_bg = "#3A3426"
            self._disabled_fg = "#7A7058"
        elif variant == "danger":
            self._bg = C_ERR_BG
            self._hover = "#441B22"
            self._fg = C_ERR_FG
            self._disabled_bg = "#191B24"
            self._disabled_fg = "#545D70"
        else:
            self._bg = C_BTN
            self._hover = C_BTN_HOVER
            self._fg = C_TEXT
            self._disabled_bg = "#171E2C"
            self._disabled_fg = "#586378"

        kw = dict(
            text=text,
            command=command,
            font=("Segoe UI", 9, "bold" if variant == "primary" else "normal"),
            relief=tk.FLAT,
            bd=0,
            cursor="hand2" if state == tk.NORMAL else "arrow",
            padx=padx,
            pady=pady,
            activebackground=self._hover,
            activeforeground=self._fg,
        )
        if width is not None:
            kw["width"] = width
        super().__init__(master, **kw)
        self.set_state(state)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def _on_enter(self, _e=None) -> None:
        if str(self["state"]) == tk.NORMAL:
            super().configure(bg=self._hover)

    def _on_leave(self, _e=None) -> None:
        if str(self["state"]) == tk.NORMAL:
            super().configure(bg=self._bg)

    def set_state(self, state: str) -> None:
        if state == tk.DISABLED:
            super().configure(
                state=tk.DISABLED,
                bg=self._disabled_bg,
                fg=self._disabled_fg,
                disabledforeground=self._disabled_fg,
                cursor="arrow",
            )
        else:
            super().configure(
                state=tk.NORMAL,
                bg=self._bg,
                fg=self._fg,
                cursor="hand2",
            )


class SilverKeyDumperApp:
    def __init__(self, root: tk.Tk, auto_mode: bool = False) -> None:
        self.root = root
        self.auto_mode = auto_mode
        self.exit_code = 0
        self.root.title("Silver Key Dumper - personal research build")
        self.root.geometry("940x670")
        self.root.minsize(860, 600)
        self.root.configure(bg=C_BG)

        self._logo_photo: Optional[ImageTk.PhotoImage] = None
        self._dlg_logo_photo: Optional[ImageTk.PhotoImage] = None
        self._icon_photo: Optional[ImageTk.PhotoImage] = None
        self._load_branding_assets()
        _enable_dark_titlebar(self.root)

        self.admin_ok = is_admin()
        self.detected_pid: Optional[int] = None
        self.agreed_var = tk.BooleanVar(value=bool(auto_mode))
        local_cfg = load_local_config()
        self.auto_push_var = tk.BooleanVar(
            value=True if auto_mode else bool(local_cfg.get("auto_push", False))
        )

        initial_game = _find_default_game_dir()
        initial_paks = (
            initial_game
            if initial_game and os.path.isdir(os.path.join(initial_game, "SilverPalace", "Content", "Paks"))
            else ""
        )
        self.game_dir_var = tk.StringVar(value=initial_game)
        self.paks_dir_var = tk.StringVar(value=initial_paks)
        self.ref_utoc_var = tk.StringVar(value="")
        self.out_dir_var = tk.StringVar(value=_default_output_dir())
        self.stage_var = tk.StringVar(value="Idle")
        self.pct_var = tk.StringVar(value="0.0%")
        self.paks_count_var = tk.StringVar(value="")
        self.progress_var = tk.DoubleVar(value=0.0)

        self._ui_queue: queue.Queue = queue.Queue()
        self._cancel_event = threading.Event()
        self._worker: Optional[threading.Thread] = None
        self._active_proc: Optional[subprocess.Popen] = None
        self._proc_lock = threading.Lock()

        self._configure_ttk_styles()
        self._build_ui()
        self._refresh_environment()
        self._poll_queue()

        self.root.after(150, self._on_startup_dialogs)

    def _load_branding_assets(self) -> None:
        ico_path = _resource_path(os.path.join("assets", "gratia.ico"))
        png_path = _resource_path(os.path.join("assets", "gratia.png"))
        if os.path.isfile(ico_path):
            try:
                self.root.iconbitmap(default=ico_path)
            except Exception:
                pass
        if Image is not None and ImageTk is not None and os.path.isfile(png_path):
            try:
                orig = Image.open(png_path).convert("RGBA")
                # Exact original Gratia artwork scaled cleanly without modifying or redrawing
                logo_img = orig.copy()
                logo_img.thumbnail((64, 64), Image.Resampling.LANCZOS)
                self._logo_photo = ImageTk.PhotoImage(logo_img)

                dlg_img = orig.copy()
                dlg_img.thumbnail((52, 52), Image.Resampling.LANCZOS)
                self._dlg_logo_photo = ImageTk.PhotoImage(dlg_img)

                icon_img = orig.copy()
                icon_img.thumbnail((64, 64), Image.Resampling.LANCZOS)
                self._icon_photo = ImageTk.PhotoImage(icon_img)
                self.root.iconphoto(True, self._icon_photo)
            except Exception:
                pass

    def _configure_ttk_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Gold.Horizontal.TProgressbar",
            troughcolor=C_INPUT,
            background=C_GOLD,
            bordercolor=C_BORDER,
            lightcolor=C_GOLD,
            darkcolor=C_GOLD,
            thickness=10,
        )

    def _make_card(self, parent: tk.Misc, padx: int = 12, pady: int = 10) -> tk.Frame:
        outer = tk.Frame(
            parent,
            bg=C_CARD,
            highlightthickness=1,
            highlightbackground=C_BORDER,
            highlightcolor=C_BORDER,
            padx=padx,
            pady=pady,
        )
        return outer

    def _make_pill(self, parent: tk.Misc, text: str, bg: str, fg: str, bd: str) -> tk.Label:
        return tk.Label(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=3,
            highlightthickness=1,
            highlightbackground=bd,
        )

    def _build_ui(self) -> None:
        container = tk.Frame(self.root, bg=C_BG, padx=14, pady=12)
        container.pack(fill=tk.BOTH, expand=True)

        # Header Card (Gratia logo + Title + Status Pills)
        hdr = self._make_card(container, padx=14, pady=10)
        hdr.pack(fill=tk.X, pady=(0, 10))

        # Left logo frame
        logo_box = tk.Frame(
            hdr,
            bg=C_CARD_ALT,
            width=68,
            height=68,
            highlightthickness=1,
            highlightbackground=C_GOLD,
        )
        logo_box.pack(side=tk.LEFT, padx=(0, 14))
        logo_box.pack_propagate(False)
        if self._logo_photo is not None:
            tk.Label(logo_box, image=self._logo_photo, bg=C_CARD_ALT).pack(expand=True)
        else:
            tk.Label(logo_box, text="SKD", fg=C_GOLD, bg=C_CARD_ALT, font=("Segoe UI", 14, "bold")).pack(expand=True)

        # Middle title stack
        title_box = tk.Frame(hdr, bg=C_CARD)
        title_box.pack(side=tk.LEFT, fill=tk.Y)

        top_title = tk.Frame(title_box, bg=C_CARD)
        top_title.pack(anchor=tk.W, pady=(2, 2))
        tk.Label(
            top_title,
            text="Silver Key Dumper",
            fg=C_TEXT,
            bg=C_CARD,
            font=("Segoe UI", 14, "bold"),
        ).pack(side=tk.LEFT)
        tk.Label(
            top_title,
            text="RESEARCH BUILD",
            fg=C_GOLD,
            bg="#25221A",
            font=("Segoe UI", 7, "bold"),
            padx=7,
            pady=2,
            highlightthickness=1,
            highlightbackground="#4F4020",
        ).pack(side=tk.LEFT, padx=(10, 0))

        tk.Label(
            title_box,
            text="Read-only UE 5.4 AES keychain extractor  ·  FModel endpoint & archive verifier",
            fg=C_MUTED,
            bg=C_CARD,
            font=("Segoe UI", 9),
        ).pack(anchor=tk.W)

        # Right status pills
        pills_box = tk.Frame(hdr, bg=C_CARD)
        pills_box.pack(side=tk.RIGHT, anchor=tk.E)

        row_pills_top = tk.Frame(pills_box, bg=C_CARD)
        row_pills_top.pack(anchor=tk.E, pady=(0, 4))

        self.lbl_admin = self._make_pill(row_pills_top, "Admin: checking...", C_INFO_BG, C_INFO_FG, C_INFO_BD)
        self.lbl_admin.pack(side=tk.LEFT, padx=(0, 6))

        self.lbl_proc = self._make_pill(row_pills_top, "Process: checking...", C_INFO_BG, C_INFO_FG, C_INFO_BD)
        self.lbl_proc.pack(side=tk.LEFT)

        row_pills_bot = tk.Frame(pills_box, bg=C_CARD)
        row_pills_bot.pack(anchor=tk.E)

        self.lbl_build = self._make_pill(row_pills_bot, "Build: unknown", C_CARD_ALT, C_MUTED, C_BORDER)
        self.lbl_build.pack(side=tk.LEFT)

        if not self.admin_ok:
            self.btn_elevate = FlatButton(
                row_pills_bot,
                text="Relaunch as Admin (UAC)",
                command=self._on_relaunch_admin,
                variant="primary",
                padx=8,
                pady=2,
            )
            self.btn_elevate.pack(side=tk.LEFT, padx=(6, 0))

        # Elevation warning banner when not elevated
        if not self.admin_ok:
            warn = tk.Frame(
                container,
                bg=C_ERR_BG,
                highlightthickness=1,
                highlightbackground=C_ERR_BD,
                padx=10,
                pady=6,
            )
            warn.pack(fill=tk.X, pady=(0, 10))
            tk.Label(
                warn,
                text=(
                    "Standard user mode: Windows / ACE blocks OpenProcess(PROCESS_VM_READ). "
                    "Click 'Relaunch as Admin (UAC)' before dumping."
                ),
                fg=C_ERR_FG,
                bg=C_ERR_BG,
                font=("Segoe UI", 9),
                anchor=tk.W,
            ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Paths Card
        paths = self._make_card(container, padx=12, pady=10)
        paths.pack(fill=tk.X, pady=(0, 10))

        paths_hdr = tk.Frame(paths, bg=C_CARD)
        paths_hdr.grid(row=0, column=0, columnspan=3, sticky=tk.EW, pady=(0, 6))
        tk.Label(paths_hdr, text="PATHS & ARCHIVES", fg=C_MUTED, bg=C_CARD, font=("Segoe UI", 8, "bold")).pack(
            side=tk.LEFT
        )
        tk.Label(paths_hdr, textvariable=self.paks_count_var, fg=C_GOLD, bg=C_CARD, font=("Segoe UI", 8, "bold")).pack(
            side=tk.RIGHT
        )

        self._add_path_row(paths, 1, "Game folder", self.game_dir_var, self._browse_game_dir)
        self._add_path_row(paths, 2, "Paks folder", self.paks_dir_var, self._browse_paks_dir)
        self._add_path_row(paths, 3, "Ref .utoc", self.ref_utoc_var, self._browse_ref_utoc)
        self._add_path_row(paths, 4, "Output folder", self.out_dir_var, self._browse_out_dir)
        paths.columnconfigure(1, weight=1)

        # Controls & Disclaimer Card
        ctrl = self._make_card(container, padx=12, pady=10)
        ctrl.pack(fill=tk.X, pady=(0, 10))

        self.chk_agree = tk.Checkbutton(
            ctrl,
            text=DISCLAIMER_TEXT,
            variable=self.agreed_var,
            command=self._update_buttons,
            bg=C_CARD,
            fg=C_TEXT,
            activebackground=C_CARD,
            activeforeground=C_TEXT,
            selectcolor=C_INPUT,
            font=("Segoe UI", 9),
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self.chk_agree.pack(anchor=tk.W, pady=(0, 4))

        self.chk_auto_push = tk.Checkbutton(
            ctrl,
            text="Auto-push to silver-palace-keys after dump",
            variable=self.auto_push_var,
            command=self._on_toggle_auto_push,
            bg=C_CARD,
            fg=C_MUTED,
            activebackground=C_CARD,
            activeforeground=C_TEXT,
            selectcolor=C_INPUT,
            font=("Segoe UI", 9),
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self.chk_auto_push.pack(anchor=tk.W, pady=(0, 8))

        btn_row = tk.Frame(ctrl, bg=C_CARD)
        btn_row.pack(fill=tk.X)

        self.btn_detect = FlatButton(btn_row, text="Detect game", command=self._on_detect_game)
        self.btn_detect.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_dump = FlatButton(
            btn_row, text="Dump keys", command=self._on_dump_keys, variant="primary", state=tk.DISABLED
        )
        self.btn_dump.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_cancel = FlatButton(
            btn_row, text="Cancel", command=self._on_cancel, variant="danger", state=tk.DISABLED
        )
        self.btn_cancel.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_open_out = FlatButton(btn_row, text="Open output folder", command=self._on_open_output)
        self.btn_open_out.pack(side=tk.LEFT)

        self.btn_about = FlatButton(btn_row, text="About / Legal", command=self._on_about)
        self.btn_about.pack(side=tk.RIGHT)

        # Progress Card
        prog = self._make_card(container, padx=12, pady=8)
        prog.pack(fill=tk.X, pady=(0, 10))

        prog_top = tk.Frame(prog, bg=C_CARD)
        prog_top.pack(fill=tk.X, pady=(0, 5))
        tk.Label(prog_top, textvariable=self.stage_var, fg=C_TEXT, bg=C_CARD, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        tk.Label(prog_top, textvariable=self.pct_var, fg=C_GOLD, bg=C_CARD, font=("Segoe UI", 9, "bold")).pack(
            side=tk.RIGHT
        )

        self.pbar = ttk.Progressbar(
            prog,
            variable=self.progress_var,
            maximum=100.0,
            mode="determinate",
            style="Gold.Horizontal.TProgressbar",
        )
        self.pbar.pack(fill=tk.X)

        # Log Card
        log_card = self._make_card(container, padx=10, pady=8)
        log_card.pack(fill=tk.BOTH, expand=True)

        log_hdr = tk.Frame(log_card, bg=C_CARD)
        log_hdr.pack(fill=tk.X, pady=(0, 5))
        tk.Label(log_hdr, text="ACTIVITY LOG", fg=C_MUTED, bg=C_CARD, font=("Segoe UI", 8, "bold")).pack(side=tk.LEFT)
        FlatButton(log_hdr, text="Clear", command=self._clear_log, padx=8, pady=1).pack(side=tk.RIGHT)

        self.txt_log = scrolledtext.ScrolledText(
            log_card,
            wrap=tk.WORD,
            state=tk.DISABLED,
            font=("Consolas", 9),
            height=10,
            bg=C_INPUT,
            fg="#CBD5E1",
            insertbackground=C_GOLD,
            selectbackground="#294066",
            relief=tk.FLAT,
            bd=6,
            highlightthickness=1,
            highlightbackground=C_BORDER,
        )
        self.txt_log.pack(fill=tk.BOTH, expand=True)
        self.txt_log.tag_config("ts", foreground="#64748B")
        self.txt_log.tag_config("ok", foreground=C_OK_FG)
        self.txt_log.tag_config("err", foreground=C_ERR_FG)
        self.txt_log.tag_config("gold", foreground=C_GOLD)

    def _add_path_row(self, parent: tk.Frame, row: int, label: str, var: tk.StringVar, cmd) -> None:
        tk.Label(
            parent, text=label, width=12, anchor=tk.W, fg=C_MUTED, bg=C_CARD, font=("Segoe UI", 9)
        ).grid(row=row, column=0, sticky=tk.W, pady=3)
        ent = tk.Entry(
            parent,
            textvariable=var,
            bg=C_INPUT,
            fg=C_TEXT,
            insertbackground=C_GOLD,
            selectbackground="#294066",
            relief=tk.FLAT,
            bd=5,
            font=("Segoe UI", 9),
            highlightthickness=1,
            highlightbackground=C_BORDER,
            highlightcolor=C_GOLD,
        )
        ent.grid(row=row, column=1, sticky=tk.EW, padx=(6, 8), pady=3)
        FlatButton(parent, text="Browse...", command=cmd, width=9, padx=8, pady=3).grid(row=row, column=2, pady=3)

    def _clear_log(self) -> None:
        self.txt_log.configure(state=tk.NORMAL)
        self.txt_log.delete("1.0", tk.END)
        self.txt_log.configure(state=tk.DISABLED)

    def _log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        tag = None
        if any(k in msg for k in ("ERROR", "FAILED", "MISSING", "not found")):
            tag = "err"
        elif any(k in msg for k in ("HIT", "Wrote:", "Detected", "confirmed", "Auto-detected", "Pushed ", "Published ")):
            tag = "ok"
        elif msg.startswith("===") or msg.startswith("Game build:") or "No changes" in msg or "GitHub push skipped" in msg:
            tag = "gold"

        self.txt_log.configure(state=tk.NORMAL)
        self.txt_log.insert(tk.END, f"[{ts}] ", "ts")
        if tag:
            self.txt_log.insert(tk.END, msg + "\n", tag)
        else:
            self.txt_log.insert(tk.END, msg + "\n")
        self.txt_log.see(tk.END)
        self.txt_log.configure(state=tk.DISABLED)

    def _on_toggle_auto_push(self) -> None:
        save_local_config_if_exists({"auto_push": bool(self.auto_push_var.get())})

    def _finish_auto(self, code: int) -> None:
        self.exit_code = code
        try:
            self.root.destroy()
        except Exception:
            pass

    def _on_startup_dialogs(self) -> None:
        if self.auto_mode:
            self._update_buttons()
            self._log("[--auto] Running automatic Detect -> Dump -> Verify -> Push pipeline...")
            if not self.admin_ok:
                self._log("ERROR: [--auto] Administrator privileges required for ReadProcessMemory.")
                self.root.after(800, lambda: self._finish_auto(1))
                return
            self._on_dump_keys()
            return
        self._show_disclaimer_dialog()

    def _show_disclaimer_dialog(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Personal Research Disclaimer")
        dlg.configure(bg=C_BG)
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.resizable(False, False)
        _enable_dark_titlebar(dlg)

        body = tk.Frame(dlg, bg=C_BG, padx=18, pady=16)
        body.pack(fill=tk.BOTH, expand=True)

        top = tk.Frame(body, bg=C_BG)
        top.pack(fill=tk.X, pady=(0, 12))
        if self._dlg_logo_photo is not None:
            tk.Label(
                top,
                image=self._dlg_logo_photo,
                bg=C_CARD_ALT,
                highlightthickness=1,
                highlightbackground=C_GOLD,
            ).pack(side=tk.LEFT, padx=(0, 12))

        tk.Label(
            top,
            text=(
                "Silver Key Dumper reads AES keys solely from your own locally running\n"
                "Silver Palace client using read-only ReadProcessMemory.\n\n"
                "No DLL injection, no hooks, no binary patches, no asset redistribution.\n"
                "Note: Reading memory of an ACE-protected process carries account/HWID risk."
            ),
            fg=C_TEXT,
            bg=C_BG,
            font=("Segoe UI", 9),
            justify=tk.LEFT,
        ).pack(side=tk.LEFT, anchor=tk.W)

        chk = tk.Checkbutton(
            body,
            text=DISCLAIMER_TEXT,
            variable=self.agreed_var,
            bg=C_BG,
            fg=C_GOLD,
            activebackground=C_BG,
            activeforeground=C_GOLD,
            selectcolor=C_INPUT,
            font=("Segoe UI", 9, "bold"),
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        chk.pack(anchor=tk.W, pady=(0, 14))

        def close_dlg() -> None:
            self._update_buttons()
            dlg.destroy()

        FlatButton(body, text="Continue", command=close_dlg, variant="primary", padx=16, pady=5).pack(anchor=tk.E)
        dlg.protocol("WM_DELETE_WINDOW", close_dlg)

        dlg.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width() - dlg.winfo_width()) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - dlg.winfo_height()) // 2
        dlg.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _sync_paks_and_ref(self, source_dir: str, log_counts: bool = True) -> None:
        if not source_dir or not os.path.isdir(source_dir):
            self.paks_count_var.set("")
            return
        files = discover_pak_files(source_dir)
        paks_n = sum(1 for p in files if p.lower().endswith(".pak"))
        utocs_n = sum(1 for p in files if p.lower().endswith(".utoc"))
        self.paks_count_var.set(f"{len(files):,} archives ({paks_n} .pak · {utocs_n} .utoc)")
        auto_ref = find_reference_utoc(source_dir)
        self.ref_utoc_var.set(auto_ref or "")
        if log_counts:
            self._log(
                f"Auto-detected {len(files)} archives ({paks_n} .pak, {utocs_n} .utoc)"
                + (f"; ref .utoc: {os.path.basename(auto_ref)}" if auto_ref else "; no encrypted ref .utoc found")
            )

    def _apply_game_dir(self, raw_dir: str, sync_paks: bool = True) -> None:
        game_root = resolve_game_root(raw_dir)
        self.game_dir_var.set(game_root)
        build = read_game_build(game_root)
        self.lbl_build.configure(text=f"Build: {build['display']}")
        self._log(f"Game folder: {game_root} (build: {build['display']})")
        if sync_paks:
            if os.path.isdir(os.path.join(game_root, "SilverPalace", "Content", "Paks")):
                self.paks_dir_var.set(game_root)
                self._sync_paks_and_ref(game_root, log_counts=True)
            elif self.paks_dir_var.get().strip():
                self._sync_paks_and_ref(self.paks_dir_var.get().strip(), log_counts=True)

    def _refresh_environment(self) -> None:
        if self.admin_ok:
            self.lbl_admin.configure(text="Admin: Elevated", bg=C_OK_BG, fg=C_OK_FG, highlightbackground=C_OK_BD)
        else:
            self.lbl_admin.configure(text="Admin: Standard User", bg=C_ERR_BG, fg=C_ERR_FG, highlightbackground=C_ERR_BD)

        self._on_detect_game(silent=True)
        game_dir = self.game_dir_var.get().strip()
        if game_dir:
            build = read_game_build(game_dir)
            self.lbl_build.configure(text=f"Build: {build['display']}")

        paks_src = self.paks_dir_var.get().strip() or game_dir
        if paks_src and os.path.isdir(paks_src):
            self._sync_paks_and_ref(paks_src, log_counts=True)
        else:
            self._log("Select Game folder or Paks folder to auto-detect .pak and .utoc files.")

    def _update_buttons(self) -> None:
        running = self._worker is not None and self._worker.is_alive()
        if running:
            self.btn_dump.set_state(tk.DISABLED)
            self.btn_detect.set_state(tk.DISABLED)
            self.btn_cancel.set_state(tk.NORMAL)
        else:
            self.btn_detect.set_state(tk.NORMAL)
            self.btn_cancel.set_state(tk.DISABLED)
            self.btn_dump.set_state(tk.NORMAL if self.agreed_var.get() else tk.DISABLED)

    def _browse_game_dir(self) -> None:
        d = filedialog.askdirectory(initialdir=self.game_dir_var.get() or "D:\\")
        if d:
            self._apply_game_dir(d, sync_paks=True)

    def _browse_paks_dir(self) -> None:
        d = filedialog.askdirectory(initialdir=self.paks_dir_var.get() or "D:\\")
        if d:
            self.paks_dir_var.set(d)
            self._sync_paks_and_ref(d, log_counts=True)

    def _browse_ref_utoc(self) -> None:
        initial = self.paks_dir_var.get().strip() or "D:\\"
        p = filedialog.askopenfilename(
            initialdir=initial,
            title="Select reference encrypted .utoc",
            filetypes=[("UE IoStore TOC", "*.utoc"), ("All files", "*.*")],
        )
        if p:
            self.ref_utoc_var.set(p)
            self._log(f"Reference .utoc selected: {p}")

    def _browse_out_dir(self) -> None:
        d = filedialog.askdirectory(initialdir=self.out_dir_var.get() or os.getcwd())
        if d:
            self.out_dir_var.set(d)
            self._log(f"Output folder set: {d}")

    def _on_relaunch_admin(self) -> None:
        if relaunch_as_admin():
            self.root.destroy()
        else:
            messagebox.showerror("UAC Elevation", "Failed or cancelled UAC elevation prompt.")

    def _on_detect_game(self, silent: bool = False) -> None:
        procs = find_processes(TARGET_PROCESS)
        if procs:
            pid, name = procs[0]
            self.detected_pid = pid
            self.lbl_proc.configure(text=f"PID {pid}", bg=C_OK_BG, fg=C_OK_FG, highlightbackground=C_OK_BD)
            if not silent:
                self._log(f"Detected {name} (PID {pid})")
            exe_path = get_process_exe_path(pid)
            detected_game = resolve_game_dir_from_exe(exe_path) if exe_path else None
            if detected_game:
                cur_game = os.path.normcase(os.path.abspath(self.game_dir_var.get().strip() or ""))
                new_game = os.path.normcase(os.path.abspath(detected_game))
                if cur_game != new_game or not silent:
                    self._apply_game_dir(
                        detected_game, sync_paks=(cur_game != new_game or not self.paks_dir_var.get().strip())
                    )
        else:
            self.detected_pid = None
            self.lbl_proc.configure(text="Game: Not Running", bg=C_ERR_BG, fg=C_ERR_FG, highlightbackground=C_ERR_BD)
            if not silent:
                self._log(f"Process {TARGET_PROCESS} not found. Launch the game and log in first.")

    def _on_open_output(self) -> None:
        out_dir = self.out_dir_var.get().strip()
        if not out_dir:
            return
        os.makedirs(out_dir, exist_ok=True)
        os.startfile(out_dir)

    def _on_about(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("About / Legal")
        dlg.configure(bg=C_BG)
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.resizable(False, False)
        _enable_dark_titlebar(dlg)

        body = tk.Frame(dlg, bg=C_BG, padx=18, pady=16)
        body.pack(fill=tk.BOTH, expand=True)

        row = tk.Frame(body, bg=C_BG)
        row.pack(fill=tk.X, pady=(0, 12))
        if self._dlg_logo_photo is not None:
            tk.Label(
                row,
                image=self._dlg_logo_photo,
                bg=C_CARD_ALT,
                highlightthickness=1,
                highlightbackground=C_GOLD,
            ).pack(side=tk.LEFT, anchor=tk.N, padx=(0, 12))

        tk.Label(
            row,
            text=ABOUT_LEGAL_TEXT,
            fg=C_TEXT,
            bg=C_BG,
            font=("Segoe UI", 9),
            justify=tk.LEFT,
        ).pack(side=tk.LEFT, anchor=tk.W)

        FlatButton(body, text="Close", command=dlg.destroy, variant="primary", padx=14, pady=4).pack(anchor=tk.E)
        dlg.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width() - dlg.winfo_width()) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - dlg.winfo_height()) // 2
        dlg.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _on_cancel(self) -> None:
        self._cancel_event.set()
        self._log("Cancelling scan...")
        self.stage_var.set("Cancelling...")
        with self._proc_lock:
            if self._active_proc is not None and self._active_proc.poll() is None:
                try:
                    self._active_proc.terminate()
                except Exception:
                    pass

    def _on_dump_keys(self) -> None:
        def abort_or_alert(title: str, msg: str, warn: bool = True) -> None:
            self._log(f"ERROR: {msg}")
            if self.auto_mode:
                self.root.after(800, lambda: self._finish_auto(1))
            elif warn:
                messagebox.showwarning(title, msg)
            else:
                messagebox.showerror(title, msg)

        if not self.agreed_var.get():
            abort_or_alert("Disclaimer", f"Please check:\n{DISCLAIMER_TEXT}")
            return

        if not self.admin_ok:
            if not self.auto_mode and messagebox.askyesno(
                "Administrator Required",
                "Reading game process memory requires Administrator privileges.\n"
                "Relaunch Silver Key Dumper as Administrator (UAC) now?",
            ):
                self._on_relaunch_admin()
            elif self.auto_mode:
                abort_or_alert("Administrator Required", "Administrator privileges required for --auto mode.", warn=False)
            return

        self._on_detect_game(silent=False)
        if self.detected_pid is None:
            abort_or_alert(
                "Game Not Found",
                f"{TARGET_PROCESS} was not found. Start Silver Palace, log in to the game world, and try again.",
            )
            return

        paks_dir = self.paks_dir_var.get().strip()
        if not os.path.isdir(paks_dir):
            abort_or_alert("Invalid Paks Folder", f"Paks folder does not exist: {paks_dir}", warn=False)
            return

        ref_utoc = self.ref_utoc_var.get().strip()
        if not ref_utoc or not os.path.isfile(ref_utoc):
            ref_utoc = find_reference_utoc(paks_dir) or ""
            if ref_utoc:
                self.ref_utoc_var.set(ref_utoc)
            elif self.auto_mode:
                abort_or_alert("Missing Reference .utoc", "No encrypted reference .utoc found for --auto mode.", warn=False)
                return
            else:
                self._browse_ref_utoc()
                ref_utoc = self.ref_utoc_var.get().strip()
                if not ref_utoc or not os.path.isfile(ref_utoc):
                    return

        out_dir = self.out_dir_var.get().strip()
        if not out_dir:
            abort_or_alert("Invalid Output Folder", "Please select an output folder.", warn=False)
            return

        keybf_exe = _resource_path("keybf.exe")
        if not os.path.isfile(keybf_exe):
            abort_or_alert("Missing Binary", f"Bundled keybf.exe not found at: {keybf_exe}", warn=False)
            return

        self._cancel_event.clear()
        self.progress_var.set(0.0)
        self.pct_var.set("0.0%")
        self.stage_var.set("Starting...")
        auto_push = bool(self.auto_push_var.get())
        self._worker = threading.Thread(
            target=self._run_pipeline,
            args=(self.detected_pid, self.game_dir_var.get().strip(), paks_dir, ref_utoc, out_dir, keybf_exe, auto_push),
            daemon=True,
        )
        self._update_buttons()
        self._worker.start()

    def _run_keybf(self, keybf_exe: str, pid: int, block_hex: str, label: str) -> tuple[Optional[int], Optional[bytes]]:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        proc = subprocess.Popen(
            [keybf_exe, str(pid), block_hex],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            creationflags=creationflags,
        )
        with self._proc_lock:
            self._active_proc = proc

        hit_addr: Optional[int] = None
        hit_key: Optional[bytes] = None
        total_bytes = 0

        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if self._cancel_event.is_set():
                    proc.terminate()
                    break
                line = raw_line.strip()
                if not line:
                    continue
                if line.startswith("threads="):
                    self._ui_queue.put(("log", f"keybf.exe initialized ({line})"))
                elif line.startswith("TOTAL "):
                    try:
                        total_bytes = int(line.split()[1])
                        self._ui_queue.put(("log", f"{label}: readable committed RAM = {total_bytes >> 20} MB"))
                    except Exception:
                        pass
                elif line.startswith("PROGRESS "):
                    parts = line.split()
                    if len(parts) >= 3:
                        try:
                            scanned = int(parts[1])
                            tot = int(parts[2]) or total_bytes
                            pct = min(70.0, (scanned / tot) * 70.0) if tot > 0 else 0.0
                            stage = f"{label}: {pct / 0.70:.1f}% ({scanned >> 20} / {tot >> 20} MB)"
                            self._ui_queue.put(("progress", pct, stage))
                        except Exception:
                            pass
                elif line.startswith("HIT "):
                    m = re.search(r"addr=([0-9a-fA-F]+)\s+key=([0-9a-fA-F]{64})", line)
                    if m:
                        hit_addr = int(m.group(1), 16)
                        hit_key = bytes.fromhex(m.group(2))
                        self._ui_queue.put(("log", f"keybf HIT at 0x{hit_addr:x} (key={m.group(2)[:16]}...)"))
                elif line.startswith("OpenProcess failed"):
                    raise RuntimeError(f"keybf.exe: {line}")
            rc = proc.wait()
            if self._cancel_event.is_set():
                return None, None
            if hit_key is None:
                self._ui_queue.put(("log", f"keybf.exe exited with code {rc} without a hit."))
            return hit_addr, hit_key
        finally:
            with self._proc_lock:
                self._active_proc = None

    def _run_pipeline(
        self,
        pid: int,
        game_dir: str,
        paks_dir: str,
        ref_utoc: str,
        out_dir: str,
        keybf_exe: str,
        auto_push: bool = False,
    ) -> None:
        try:
            q = self._ui_queue
            q.put(("log", f"=== Starting dump for PID {pid} ==="))
            build_info = read_game_build(game_dir)
            q.put(("log", f"Game build: {build_info['display']}"))

            ref_info = parse_utoc(ref_utoc)
            if not ref_info or not ref_info.encrypted or len(ref_info.sample_cipher) < 16:
                raise RuntimeError(f"Invalid or unencrypted reference .utoc: {ref_utoc}")

            ref_block_hex = ref_info.sample_cipher[:16].hex()
            q.put(("log", f"Reference .utoc: {ref_info.name} (GUID {ref_info.fmodel_guid}, block={ref_block_hex})"))
            q.put(("progress", 1.0, "Stage 1/4: Scanning RAM with AES-NI (keybf)..."))

            hit_addr, found_key = self._run_keybf(keybf_exe, pid, ref_block_hex, "Stage 1/4: AES-NI RAM scan")
            if self._cancel_event.is_set():
                q.put(("cancelled",))
                return
            if hit_addr is None or found_key is None:
                raise RuntimeError(
                    "AES-NI brute-force found no matching key in RAM. "
                    "Make sure the game is logged in and at the character/world screen."
                )

            q.put(("progress", 72.0, "Stage 2/4: Locating 56-byte keychain table..."))

            def mem_prog(scanned: int, total: int) -> None:
                pct = 72.0 + (min(1.0, scanned / total) * 13.0 if total > 0 else 0.0)
                q.put(("progress", pct, f"Stage 2/4: Searching key table... {scanned >> 20}/{total >> 20} MB"))

            with ProcessReader(pid) as reader:
                table_addr, dump_bytes, ok_pages, fail_pages = reader.locate_and_dump_keychain(
                    hit_addr=hit_addr,
                    found_key=found_key,
                    ref_guid=ref_info.guid,
                    progress_cb=mem_prog,
                    cancel_check=self._cancel_event.is_set,
                    log_cb=lambda m: q.put(("log", m)),
                )

            if self._cancel_event.is_set():
                q.put(("cancelled",))
                return

            q.put((
                "log",
                f"Dumped {len(dump_bytes) >> 10} KB from 0x{table_addr:x} (4KB pages ok={ok_pages}, fail={fail_pages})",
            ))

            q.put(("progress", 86.0, "Stage 3/4: Parsing 56-byte keychain entries..."))
            keychain = parse_keychain_dump(dump_bytes)
            q.put(("log", f"Parsed {len(keychain)} unique GUID entries from keychain dump."))

            extra_main: list[bytes] = []
            if ZERO_GUID not in keychain:
                q.put(("log", "Main GUID 0000... not in contiguous dump; checking encrypted GUID-0 .utoc..."))
                for p in discover_pak_files(paks_dir):
                    if p.lower().endswith(".utoc"):
                        u = parse_utoc(p)
                        if u and u.guid == ZERO_GUID and u.encrypted and len(u.sample_cipher) >= 16:
                            _, mk = self._run_keybf(keybf_exe, pid, u.sample_cipher[:16].hex(), "Fallback main-key scan")
                            if mk:
                                extra_main.append(mk)
                            break

            if self._cancel_event.is_set():
                q.put(("cancelled",))
                return

            q.put(("progress", 88.0, "Stage 4/4: Verifying all .pak and .utoc archives..."))

            def ver_prog(done: int, tot: int) -> None:
                pct = 88.0 + (done / tot) * 11.0 if tot > 0 else 99.0
                q.put(("progress", pct, f"Stage 4/4: Verifying archives ({done}/{tot})..."))

            result = verify_all_archives(
                paks_dir=paks_dir,
                keychain=keychain,
                extra_main_candidates=extra_main,
                progress_cb=ver_prog,
                cancel_check=self._cancel_event.is_set,
            )

            if self._cancel_event.is_set():
                q.put(("cancelled",))
                return

            q.put(("log", f"Main static key: {result.main_key_hex or 'MISSING'}"))
            q.put((
                "log",
                f"Archives: {result.total_archives} total ({result.pak_count} .pak, {result.utoc_count} .utoc) | "
                f"verified={result.verified_count}, unencrypted={result.unencrypted_count}, "
                f"dynamic_unique={len(result.dynamic_entries)}, "
                f"missing={len(result.missing_archives)}, failed={len(result.failed_archives)}",
            ))

            if result.missing_archives:
                for m in result.missing_archives[:10]:
                    q.put(("log", f"  MISSING: {m}"))
                if len(result.missing_archives) > 10:
                    q.put(("log", f"  ... and {len(result.missing_archives) - 10} more (see summary.txt)"))

            if result.failed_archives:
                for f_item in result.failed_archives[:10]:
                    q.put(("log", f"  FAILED: {f_item}"))

            written = write_outputs(out_dir, result, build_info)
            for p in written:
                q.put(("log", f"Wrote: {p}"))

            pub_res: Optional[PublishResult] = None
            if auto_push:
                q.put(("progress", 99.0, "Pushing keys to BaiNingBing673/silver-palace-keys..."))
                ver_tag = (
                    build_info.get("version_txt")
                    or build_info.get("package_version")
                    or build_info.get("display")
                    or "unknown"
                )
                pub_res = publish_keychain_outputs(
                    output_dir=out_dir,
                    build_version=ver_tag,
                    log_cb=lambda m: q.put(("log", m)),
                )

            q.put(("progress", 100.0, "Completed"))
            q.put(("done", result, out_dir, pub_res))
        except Exception as exc:
            self._ui_queue.put(("error", str(exc)))

    def _poll_queue(self) -> None:
        try:
            while True:
                item = self._ui_queue.get_nowait()
                kind = item[0]
                if kind == "log":
                    self._log(item[1])
                elif kind == "progress":
                    self.progress_var.set(item[1])
                    self.pct_var.set(f"{item[1]:.1f}%")
                    self.stage_var.set(item[2])
                elif kind == "cancelled":
                    self.stage_var.set("Cancelled")
                    self._log("Scan cancelled by user.")
                    self._update_buttons()
                    if self.auto_mode:
                        self.root.after(800, lambda: self._finish_auto(1))
                elif kind == "error":
                    self.stage_var.set("Failed")
                    self._log(f"ERROR: {item[1]}")
                    self._update_buttons()
                    if self.auto_mode:
                        self.root.after(1000, lambda: self._finish_auto(1))
                    else:
                        messagebox.showerror("Dump Failed", item[1])
                elif kind == "done":
                    result, out_dir, pub_res = item[1], item[2], item[3]
                    self._update_buttons()
                    if self.auto_mode:
                        exit_c = 1 if (pub_res and pub_res.status == "error") else 0
                        self._log(f"[--auto] Pipeline finished (exit_code={exit_c}). Closing...")
                        self.root.after(1200, lambda c=exit_c: self._finish_auto(c))
                    else:
                        push_line = f"\nGitHub push: {pub_res.message}" if pub_res is not None else ""
                        messagebox.showinfo(
                            "Dump Complete",
                            f"Exported to:\n{out_dir}\n\n"
                            f"Total archives: {result.total_archives}\n"
                            f"Verified encrypted: {result.verified_count}\n"
                            f"Unencrypted: {result.unencrypted_count}\n"
                            f"Unique dynamic keys: {len(result.dynamic_entries)}\n"
                            f"Missing: {len(result.missing_archives)} | Failed: {len(result.failed_archives)}"
                            f"{push_line}",
                        )
        except queue.Empty:
            pass
        self.root.after(50, self._poll_queue)


def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--auto", action="store_true", help="Run Detect -> Dump -> Verify -> Push -> Exit automatically")
    args, _ = parser.parse_known_args()

    _enable_dpi_awareness()
    root = tk.Tk()
    app = SilverKeyDumperApp(root, auto_mode=bool(args.auto))
    root.mainloop()
    if args.auto and app.exit_code != 0:
        sys.exit(app.exit_code)


if __name__ == "__main__":
    main()
