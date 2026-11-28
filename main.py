"""
main.py - AI Portfolio Optimizer
Wizard-based, session-only (no persistence).
"""

import json
import os
import threading
import webbrowser
from datetime import datetime
from tkinter import filedialog, messagebox

import customtkinter as ctk

import finance_engine as fe
import portfolio_io as pio

# ---------------------------------------------------------------------------
# App-wide appearance
# Same tokens as the web apps' dark theme: dark grey background, a container
# card, lighter inner boxes, and a green accent. Arial everywhere.
# ---------------------------------------------------------------------------
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

FONT_TITLE   = ("Arial", 28, "bold")
FONT_SUBTITLE = ("Arial", 15)
FONT_HEADING = ("Arial", 16, "bold")
FONT_BODY    = ("Arial", 13)
FONT_BTN     = ("Arial", 13, "bold")
FONT_SMALL   = ("Arial", 11)
FONT_MONO    = ("Consolas", 12)

COLOR_BG           = "#1e1e1e"   # window background
COLOR_PANEL        = "#2d2d30"   # the main container card
COLOR_ENTRY        = "#3c3c3c"   # boxes inside the container
COLOR_BORDER       = "#444444"   # borders and dividers
COLOR_BUTTON       = "#505050"   # secondary buttons
COLOR_BUTTON_HOVER = "#5a5a5a"
COLOR_BRAND        = "#2ecc71"   # accent: title, primary buttons, checks
COLOR_BRAND_HOVER  = "#25a35a"
COLOR_TEXT         = "#ffffff"
COLOR_MUTED        = "#b0bec5"   # secondary text
COLOR_DISABLED     = "#808080"
COLOR_ERR          = "#e74c3c"   # error text
COLOR_DANGER       = "#c0392b"   # danger buttons
COLOR_DANGER_HOVER = "#9a2e22"
COLOR_WARN         = "#f1c40f"
COLOR_WARN_BG      = "#302703"
COLOR_SUCCESS      = "#27ae60"


def _apply_theme() -> None:
    """Point customtkinter's default widget colours at the palette above, so every
    widget matches without each one needing colour arguments."""
    theme = ctk.ThemeManager.theme

    def setv(widget: str, **kw) -> None:
        d = theme.get(widget)
        if d is None:
            return
        for key, val in kw.items():
            if key not in d:
                continue
            d[key] = [val, val] if isinstance(d[key], (list, tuple)) else val

    setv("CTk", fg_color=COLOR_BG)
    setv("CTkToplevel", fg_color=COLOR_PANEL)
    setv("CTkFrame", fg_color=COLOR_ENTRY, top_fg_color=COLOR_PANEL,
         border_color=COLOR_BORDER, corner_radius=6)
    setv("CTkLabel", text_color=COLOR_TEXT)
    setv("CTkButton", corner_radius=4, border_width=0, fg_color=COLOR_BUTTON,
         hover_color=COLOR_BUTTON_HOVER, border_color=COLOR_BORDER,
         text_color=COLOR_TEXT, text_color_disabled=COLOR_DISABLED)
    setv("CTkEntry", corner_radius=4, border_width=1, fg_color=COLOR_PANEL,
         border_color=COLOR_BORDER, text_color=COLOR_TEXT,
         placeholder_text_color=COLOR_DISABLED)
    setv("CTkTextbox", corner_radius=4, border_width=1, fg_color=COLOR_PANEL,
         border_color=COLOR_BORDER, text_color=COLOR_TEXT,
         scrollbar_button_color=COLOR_BUTTON, scrollbar_button_hover_color=COLOR_BUTTON_HOVER)
    setv("CTkScrollbar", button_color=COLOR_BUTTON, button_hover_color=COLOR_BUTTON_HOVER)
    setv("CTkCheckBox", fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER,
         border_color=COLOR_DISABLED, checkmark_color=COLOR_TEXT, text_color=COLOR_TEXT,
         text_color_disabled=COLOR_DISABLED)
    setv("CTkRadioButton", fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER,
         border_color=COLOR_DISABLED, text_color=COLOR_TEXT, text_color_disabled=COLOR_DISABLED)
    setv("CTkComboBox", corner_radius=4, fg_color=COLOR_PANEL, border_color=COLOR_BORDER,
         button_color=COLOR_BUTTON, button_hover_color=COLOR_BUTTON_HOVER, text_color=COLOR_TEXT,
         dropdown_fg_color=COLOR_ENTRY, dropdown_hover_color=COLOR_BUTTON_HOVER,
         dropdown_text_color=COLOR_TEXT)
    setv("CTkOptionMenu", corner_radius=4, fg_color=COLOR_BUTTON, button_color=COLOR_BUTTON_HOVER,
         button_hover_color="#666666", text_color=COLOR_TEXT,
         dropdown_fg_color=COLOR_ENTRY, dropdown_hover_color=COLOR_BUTTON_HOVER,
         dropdown_text_color=COLOR_TEXT)
    setv("DropdownMenu", fg_color=COLOR_ENTRY, hover_color=COLOR_BUTTON_HOVER, text_color=COLOR_TEXT)


_apply_theme()

# ---------------------------------------------------------------------------
# Persistent defaults (industries only)
# ---------------------------------------------------------------------------

_DEFAULTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "defaults.json")


def _load_defaults() -> dict:
    try:
        with open(_DEFAULTS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_defaults(data: dict) -> None:
    os.makedirs(os.path.dirname(_DEFAULTS_FILE), exist_ok=True)
    with open(_DEFAULTS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# ---------------------------------------------------------------------------
# Reusable helpers
# ---------------------------------------------------------------------------

def _btn(parent, text, command, width=160, **kw):
    """Create a CTkButton. Pass any CTkButton kwarg directly (e.g. fg_color, hover_color)."""
    kw.setdefault("fg_color",    COLOR_BUTTON)
    kw.setdefault("hover_color", COLOR_BUTTON_HOVER)
    return ctk.CTkButton(
        parent, text=text, command=command, width=width, font=FONT_BTN, **kw,
    )


def _label(parent, text, font=None, anchor="w", **kw):
    return ctk.CTkLabel(parent, text=text, font=font or FONT_BODY, anchor=anchor, **kw)


def _back_btn(parent, app):
    return _btn(
        parent, "← Back", command=app.go_back, width=100,
        fg_color="transparent", border_width=1,
        border_color=COLOR_MUTED, text_color=COLOR_MUTED,
    )


# ---------------------------------------------------------------------------
# Main App
# ---------------------------------------------------------------------------

class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("AI Portfolio Optimizer")
        self.geometry("920x780")
        self.minsize(820, 680)
        self.configure(fg_color=COLOR_BG)

        # Session state - reset by restart()
        self.session: dict = {}
        self._history: list[str] = []
        self._current_page: str = "title"

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # One container card (like the web apps) holding the header and the pages.
        self.container = ctk.CTkFrame(self, fg_color=COLOR_PANEL, corner_radius=8)
        self.container.grid(row=0, column=0, sticky="nsew", padx=20, pady=20)
        self.container.grid_columnconfigure(0, weight=1)
        self.container.grid_rowconfigure(3, weight=1)

        # Header: accent title, subtitle, and the divider line under it
        _label(self.container, "AI Portfolio Optimizer", font=FONT_TITLE,
               anchor="center", text_color=COLOR_BRAND).grid(
               row=0, column=0, pady=(18, 0))
        _label(self.container, "by Mattias", font=FONT_SUBTITLE,
               anchor="center").grid(row=1, column=0, pady=(4, 0))
        ctk.CTkFrame(self.container, height=2, corner_radius=0,
                     fg_color=COLOR_BORDER).grid(
                     row=2, column=0, sticky="ew", padx=24, pady=(12, 0))

        # All pages share the same grid cell; tkraise() switches between them.
        self.body = ctk.CTkFrame(self.container, fg_color=COLOR_PANEL, corner_radius=0)
        self.body.grid(row=3, column=0, sticky="nsew")
        self.body.grid_rowconfigure(0, weight=1)
        self.body.grid_columnconfigure(0, weight=1)

        self.pages: dict[str, "WizardPage"] = {}
        for PageClass in [
            ApiKeyPage, TitlePage, SourcePage, PositionsPage,
            RecModePage, IndustriesPage, RiskProfilePage,
            BudgetPage, ModelPage, ResultPage,
        ]:
            page = PageClass(self)
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[PageClass.NAME] = page

        # Start on the API key setup page if no key is configured yet.
        start = "apikey" if not fe._GEMINI_API_KEY else "title"
        self.goto(start)

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def goto(self, name: str, push_history: bool = True) -> None:
        if push_history and self._current_page != name:
            self._history.append(self._current_page)
        self._current_page = name
        page = self.pages[name]
        page.on_show()
        page.tkraise()

    def go_back(self) -> None:
        if self._history:
            prev = self._history.pop()
            self.goto(prev, push_history=False)

    def restart(self) -> None:
        self.session = {}
        self._history = []
        self._current_page = "title"
        for page in self.pages.values():
            page.on_reset()
        self.goto("title", push_history=False)


# ---------------------------------------------------------------------------
# Base wizard page
# ---------------------------------------------------------------------------

class WizardPage(ctk.CTkFrame):
    NAME = ""

    def __init__(self, app: App):
        super().__init__(app.body, fg_color=COLOR_PANEL, corner_radius=0)
        self.app = app
        self._build()

    def _build(self):
        """Override to construct widgets."""

    def on_show(self):
        """Called every time the page becomes visible."""

    def on_reset(self):
        """Called on app restart."""


# ---------------------------------------------------------------------------
# Page 0 - API Key Setup  (shown only when GEMINI_API_KEY is not configured)
# ---------------------------------------------------------------------------

_ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
_AIKEY_URL = "https://aistudio.google.com/app/apikey"


def _write_env_key(key: str) -> None:
    """Write (or replace) GEMINI_API_KEY in the project .env file."""
    lines: list[str] = []
    if os.path.exists(_ENV_FILE):
        with open(_ENV_FILE, encoding="utf-8") as f:
            lines = f.readlines()

    found = False
    for i, line in enumerate(lines):
        if line.strip().startswith("GEMINI_API_KEY"):
            lines[i] = f"GEMINI_API_KEY={key}\n"
            found = True
            break
    if not found:
        lines.append(f"GEMINI_API_KEY={key}\n")

    with open(_ENV_FILE, "w", encoding="utf-8") as f:
        f.writelines(lines)


class ApiKeyPage(WizardPage):
    NAME = "apikey"

    def _build(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        outer = ctk.CTkFrame(self, fg_color="transparent")
        outer.grid(row=0, column=0, sticky="nsew")
        outer.grid_rowconfigure(0, weight=1)
        outer.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(outer, fg_color=COLOR_ENTRY, corner_radius=6, width=560)
        card.grid(row=0, column=0, padx=24, pady=(16, 12), sticky="nsew")
        card.grid_columnconfigure(0, weight=1)

        # ── Title ────────────────────────────────────────────────────────────
        _label(card, "Gemini API Key Setup",
               font=FONT_HEADING, anchor="center", text_color=COLOR_BRAND).grid(
               row=0, column=0, pady=(18, 4), padx=32, sticky="ew")

        _label(card,
               "This app uses Google Gemini AI. You need a free API key to continue.",
               font=FONT_SMALL, anchor="center", text_color=COLOR_MUTED,
               wraplength=480).grid(row=1, column=0, padx=32, pady=(0, 12), sticky="ew")

        # ── Step 1: get the key ───────────────────────────────────────────────
        step1 = ctk.CTkFrame(card, fg_color=COLOR_PANEL, corner_radius=6)
        step1.grid(row=2, column=0, padx=32, pady=(0, 10), sticky="ew")
        step1.grid_columnconfigure(0, weight=1)

        _label(step1, "Step 1 - Get your free API key",
               font=("Arial", 12, "bold"), anchor="w").grid(
               row=0, column=0, padx=14, pady=(10, 4), sticky="w")

        link_btn = ctk.CTkButton(
            step1,
            text="Open Google AI Studio  ↗",
            command=lambda: webbrowser.open(_AIKEY_URL),
            fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER,
            font=FONT_BTN, width=220, height=32,
        )
        link_btn.grid(row=1, column=0, padx=14, pady=(0, 4), sticky="w")

        _label(step1,
               _AIKEY_URL,
               font=FONT_SMALL, anchor="w", text_color=COLOR_MUTED).grid(
               row=2, column=0, padx=14, pady=(0, 10), sticky="w")

        # ── Step 2: paste the key ────────────────────────────────────────────
        step2 = ctk.CTkFrame(card, fg_color=COLOR_PANEL, corner_radius=6)
        step2.grid(row=3, column=0, padx=32, pady=(0, 10), sticky="ew")
        step2.grid_columnconfigure(0, weight=1)

        _label(step2, "Step 2 - Paste your key below",
               font=("Arial", 12, "bold"), anchor="w").grid(
               row=0, column=0, columnspan=2, padx=14, pady=(10, 6), sticky="w")

        entry_row = ctk.CTkFrame(step2, fg_color="transparent")
        entry_row.grid(row=1, column=0, padx=14, pady=(0, 10), sticky="ew")
        entry_row.grid_columnconfigure(0, weight=1)

        self._key_entry = ctk.CTkEntry(
            entry_row, placeholder_text="AIza…", show="•",
            font=FONT_MONO, height=36, fg_color=COLOR_ENTRY,
        )
        self._key_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self._show_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            entry_row, text="Show", variable=self._show_var,
            command=self._toggle_show, font=FONT_SMALL, width=60,
        ).grid(row=0, column=1)

        # ── Security warning ─────────────────────────────────────────────────
        warn = ctk.CTkFrame(card, fg_color=COLOR_WARN_BG, corner_radius=6)
        warn.grid(row=4, column=0, padx=32, pady=(0, 10), sticky="ew")
        warn.grid_columnconfigure(0, weight=1)

        _label(warn, "Security notice",
               font=("Arial", 11, "bold"), anchor="w",
               text_color=COLOR_WARN).grid(
               row=0, column=0, padx=14, pady=(8, 2), sticky="w")

        _label(warn,
               "Your API key grants access to your Google AI quota and billing account.\n"
               "• Never share it publicly, commit it to a repository, or send it in messages.\n"
               "• It is stored only in the local .env file in this project folder.\n"
               "• Treat it like a password - if exposed, regenerate it immediately.",
               font=FONT_SMALL, anchor="w", text_color=COLOR_WARN,
               justify="left", wraplength=460).grid(
               row=1, column=0, padx=14, pady=(0, 10), sticky="w")

        # ── Feedback label ───────────────────────────────────────────────────
        self._feedback_lbl = _label(card, "", font=FONT_SMALL, anchor="center",
                                    text_color=COLOR_MUTED)
        self._feedback_lbl.grid(row=5, column=0, padx=32, pady=(0, 4), sticky="ew")

        # ── Buttons ──────────────────────────────────────────────────────────
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=6, column=0, padx=32, pady=(0, 18), sticky="ew")
        btn_row.grid_columnconfigure(0, weight=1)

        self._save_btn = _btn(
            btn_row, "Test & Save Key",
            command=self._test_and_save,
            width=180, fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER,
        )
        self._save_btn.grid(row=0, column=0)

        # "Skip" for users who already set the key via .env manually but the
        # module-level var wasn't populated (edge case: they edited .env and
        # relaunched while the module cached empty).
        _btn(btn_row, "Already set - skip",
             command=self._skip,
             width=160, fg_color="transparent",
             border_width=1, border_color=COLOR_MUTED,
             text_color=COLOR_MUTED).grid(row=0, column=1, padx=(12, 0))

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _toggle_show(self):
        self._key_entry.configure(show="" if self._show_var.get() else "•")

    def _set_feedback(self, text: str, color: str = COLOR_MUTED):
        self._feedback_lbl.configure(text=text, text_color=color)

    def _test_and_save(self):
        key = self._key_entry.get().strip()
        if not key:
            self._set_feedback("Please enter your API key.", COLOR_ERR)
            return

        self._save_btn.configure(state="disabled", text="Validating…")
        self._set_feedback("Contacting Google AI…", COLOR_MUTED)

        def _do_validate():
            ok, err = fe.validate_api_key(key)
            self.after(0, lambda: self._on_validate_done(key, ok, err))

        threading.Thread(target=_do_validate, daemon=True).start()

    def _on_validate_done(self, key: str, ok: bool, err: str):
        self._save_btn.configure(state="normal", text="Test & Save Key")
        if not ok:
            self._set_feedback(f"Invalid key: {err[:120]}", COLOR_ERR)
            return

        try:
            _write_env_key(key)
        except Exception as exc:
            self._set_feedback(f"Could not write .env: {exc}", COLOR_ERR)
            return

        fe.set_api_key(key)
        self._set_feedback("Key saved successfully!", COLOR_BRAND)
        self.after(800, lambda: self.app.goto("title"))

    def _skip(self):
        """Reload from .env and navigate to title (for users who set the key manually)."""
        from dotenv import load_dotenv as _ld
        _ld(dotenv_path=_ENV_FILE, override=True)
        key = os.getenv("GEMINI_API_KEY", "")
        if key:
            fe.set_api_key(key)
            self.app.goto("title")
        else:
            self._set_feedback(
                "No key found in .env either. Please enter your key above.", COLOR_ERR
            )

    def on_reset(self):
        self._key_entry.delete(0, "end")
        self._set_feedback("")
        self._save_btn.configure(state="normal", text="Test & Save Key")


# ---------------------------------------------------------------------------
# Page 1 - Title
# ---------------------------------------------------------------------------

class TitlePage(WizardPage):
    NAME = "title"

    def _build(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # The app title and "by Mattias" now live in the header shown on every page.
        center = ctk.CTkFrame(self, fg_color="transparent")
        center.grid(row=0, column=0)

        _btn(center, "Optimize Portfolio  →",
             command=lambda: self.app.goto("source"),
             width=220,
             fg_color=COLOR_BRAND,
             hover_color=COLOR_BRAND_HOVER).pack()

        _btn(center, "Change API Key",
             command=lambda: self.app.goto("apikey"),
             width=140,
             fg_color="transparent",
             border_width=1,
             border_color=COLOR_MUTED,
             text_color=COLOR_MUTED).pack(pady=(16, 0))


# ---------------------------------------------------------------------------
# Page 2 - Source selection
# ---------------------------------------------------------------------------

class SourcePage(WizardPage):
    NAME = "source"

    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        _label(self, "How do you want to start?",
               font=FONT_HEADING, anchor="center", text_color=COLOR_BRAND).grid(
               row=0, column=0, pady=(28, 24))

        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.grid(row=1, column=0)

        _btn(btn_frame, "📷  Upload Portfolio Image",
             command=self._upload, width=240).pack(pady=10)

        _btn(btn_frame, "📂  Load Positions File (CSV)",
             command=self._load_file, width=240).pack(pady=10)

        _btn(btn_frame, "✏  Start from Scratch",
             command=self._scratch, width=240).pack(pady=10)

        _back_btn(self, self.app).grid(row=2, column=0, sticky="sw", padx=24, pady=16)

    def _scratch(self):
        self.app.session["positions"] = []
        self.app.goto("positions")

    def _load_file(self):
        path = filedialog.askopenfilename(
            title="Load positions",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            positions = pio.load_positions_csv(path)
        except Exception as exc:
            messagebox.showerror("Load failed", f"Could not read the file:\n{exc}")
            return
        if not positions:
            messagebox.showwarning(
                "Load positions",
                "No positions found. The file needs a header row with at least a "
                "'ticker' column (plus quantity, avg_buy_price, original_currency).")
            return
        self.app.session["positions"] = positions
        self.app.goto("positions")

    def _upload(self):
        path = filedialog.askopenfilename(
            title="Select portfolio screenshot",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp"), ("All files", "*.*")],
        )
        if not path:
            return
        dlg = _ProgressDialog(self.app, "Scanning image…")

        def do_scan():
            model = self.app.session.get("model", fe.DEFAULT_MODEL)
            positions, raw = fe.scan_portfolio_image(path, model_name=model)
            self.after(0, lambda: self._scan_done(dlg, positions, raw))

        threading.Thread(target=do_scan, daemon=True).start()

    def _scan_done(self, dlg: "_ProgressDialog", positions: list[dict], raw: str):
        dlg.close()
        if not positions:
            messagebox.showwarning("Scan result",
                                   f"No positions could be extracted.\n\n{raw[:400]}")
            self.app.session["positions"] = []
        else:
            # Unreadable numbers are kept as None (not 0) so the positions
            # page can highlight them for the user to fill in.
            clean = []
            for p in positions:
                currency = str(p.get("original_currency") or "").upper().strip()
                clean.append({
                    "ticker":            str(p.get("ticker") or "").upper().strip(),
                    "quantity":          pio.to_number(p.get("quantity")),
                    "avg_buy_price":     pio.to_number(p.get("avg_buy_price")),
                    "original_currency": currency or "USD",
                    "_currency_guessed": not currency,
                })
            self.app.session["positions"] = [p for p in clean if p["ticker"]]
            flagged = [
                p["ticker"] for p in self.app.session["positions"]
                if p["quantity"] is None or p["avg_buy_price"] is None or p["_currency_guessed"]
            ]
            if flagged:
                messagebox.showinfo(
                    "Please review",
                    "Some values could not be read from the image and are highlighted "
                    "in yellow - please check them:\n\n" + ", ".join(flagged))
        self.app.goto("positions")


# ---------------------------------------------------------------------------
# Page 3 - Review / edit positions
# ---------------------------------------------------------------------------

class PositionsPage(WizardPage):
    NAME = "positions"

    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # Header
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 8))
        hdr.grid_columnconfigure(1, weight=1)
        _label(hdr, "Review Positions", font=FONT_HEADING,
               text_color=COLOR_BRAND).grid(row=0, column=0, sticky="w")
        _btn(hdr, "💾 Export CSV", command=self._export_csv, width=130).grid(
            row=0, column=1, sticky="e", padx=(0, 8))
        _btn(hdr, "+ Add Position", command=self._add_row, width=140).grid(
            row=0, column=2, sticky="e")

        # Scrollable list
        self._scroll = ctk.CTkScrollableFrame(self, fg_color=COLOR_ENTRY, corner_radius=6)
        self._scroll.grid(row=1, column=0, sticky="nsew", padx=24, pady=4)
        self._scroll.grid_columnconfigure((0, 1, 2, 3), weight=1)

        for col, txt in enumerate(["Ticker", "Quantity", "Avg Price", "Currency"]):
            _label(self._scroll, txt, font=FONT_SMALL,
                   text_color=COLOR_MUTED).grid(row=0, column=col, sticky="w",
                                                padx=8, pady=(6, 2))

        self._rows: list[_PositionRow] = []

        # Footer
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=24, pady=14)
        footer.grid_columnconfigure(1, weight=1)
        _back_btn(footer, self.app).grid(row=0, column=0, sticky="w")
        _btn(footer, "Continue  →", command=self._continue, width=140,
             fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER).grid(
            row=0, column=2, sticky="e")

    def on_show(self):
        self._clear_rows()
        for pos in self.app.session.get("positions", []):
            self._add_row(pos)

    def on_reset(self):
        self._clear_rows()

    def _clear_rows(self):
        for r in self._rows:
            r.destroy()
        self._rows.clear()

    def _add_row(self, data: dict | None = None):
        row_idx = len(self._rows) + 1
        r = _PositionRow(self._scroll, row_idx, data, on_delete=self._delete_row)
        self._rows.append(r)

    def _delete_row(self, row: "_PositionRow"):
        row.destroy()
        self._rows.remove(row)
        for i, r in enumerate(self._rows):
            r.regrid(i + 1)

    def _export_csv(self):
        positions = [p for p in (r.get_data() for r in self._rows) if p]
        if not positions:
            messagebox.showinfo("Export CSV", "There are no complete positions to export.")
            return
        path = filedialog.asksaveasfilename(
            title="Save positions", defaultextension=".csv",
            initialfile="positions.csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            pio.save_positions_csv(path, positions)
            messagebox.showinfo("Export CSV", f"Saved {len(positions)} position(s) to:\n{path}")
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc))

    def _continue(self):
        incomplete = [r.ticker_text() for r in self._rows
                      if r.ticker_text() and r.get_data() is None]
        if incomplete and not messagebox.askyesno(
            "Incomplete positions",
            "These rows have a missing or invalid quantity / price and will be "
            f"skipped:\n\n{', '.join(incomplete)}\n\nContinue anyway?",
        ):
            return
        positions = [r.get_data() for r in self._rows]
        positions = [p for p in positions if p]
        self.app.session["positions"] = positions
        if positions:
            self.app.goto("recmode")
        else:
            self.app.session["rec_new_stocks"] = False
            self.app.goto("industries")


def _num_text(value) -> str:
    """Show a number without a trailing '.0' and without losing precision."""
    if value is None:
        return ""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(f)) if f.is_integer() else repr(f)


class _PositionRow:
    def __init__(self, parent: ctk.CTkScrollableFrame, grid_row: int,
                 data: dict | None, on_delete):
        self._parent = parent
        self._row = grid_row
        self._on_delete = on_delete

        self._ticker = ctk.CTkEntry(parent, width=100, font=FONT_BODY)
        self._qty    = ctk.CTkEntry(parent, width=100, font=FONT_BODY)
        self._price  = ctk.CTkEntry(parent, width=100, font=FONT_BODY)
        self._curr   = ctk.CTkEntry(parent, width=80,  font=FONT_BODY)
        self._del    = ctk.CTkButton(parent, text="✕", width=32, height=28,
                                     font=FONT_SMALL, fg_color=COLOR_DANGER,
                                     hover_color=COLOR_DANGER_HOVER,
                                     command=lambda: on_delete(self))
        if data:
            qty, price = data.get("quantity"), data.get("avg_buy_price")
            self._ticker.insert(0, data.get("ticker", ""))
            self._qty.insert   (0, _num_text(qty))
            self._price.insert (0, _num_text(price))
            self._curr.insert  (0, data.get("original_currency") or "USD")
            # Highlight values the scanner/loader could not read.
            if qty is None:
                self._qty.configure(border_color=COLOR_WARN)
            if price is None:
                self._price.configure(border_color=COLOR_WARN)
            if data.get("_currency_guessed"):
                self._curr.configure(border_color=COLOR_WARN)
            for entry in (self._qty, self._price, self._curr):
                entry.bind("<KeyRelease>",
                           lambda _e, w=entry: w.configure(border_color=COLOR_BORDER))

        self._grid(grid_row)

    def _grid(self, row: int):
        p = {"padx": 6, "pady": 3}
        self._ticker.grid(row=row, column=0, sticky="ew", **p)
        self._qty.grid   (row=row, column=1, sticky="ew", **p)
        self._price.grid (row=row, column=2, sticky="ew", **p)
        self._curr.grid  (row=row, column=3, sticky="ew", **p)
        self._del.grid   (row=row, column=4, padx=(4, 6), pady=3)

    def regrid(self, row: int):
        self._row = row
        self._grid(row)

    def ticker_text(self) -> str:
        return self._ticker.get().strip().upper()

    def get_data(self) -> dict | None:
        ticker = self.ticker_text()
        if not ticker:
            return None
        qty   = pio.to_number(self._qty.get())
        price = pio.to_number(self._price.get())
        if qty is None or price is None:
            return None
        curr = self._curr.get().strip().upper() or "USD"
        return {"ticker": ticker, "quantity": qty,
                "avg_buy_price": price, "original_currency": curr}

    def destroy(self):
        for w in (self._ticker, self._qty, self._price, self._curr, self._del):
            w.destroy()


# ---------------------------------------------------------------------------
# Page 4 - Recommend new stocks?
# ---------------------------------------------------------------------------

class RecModePage(WizardPage):
    NAME = "recmode"

    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        _label(self, "Suggest New Assets?",
               font=FONT_HEADING, anchor="center", text_color=COLOR_BRAND).grid(
               row=0, column=0, pady=(40, 20))

        center = ctk.CTkFrame(self, fg_color="transparent")
        center.grid(row=1, column=0)

        self._var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            center,
            text="Yes - recommend new assets to add to my portfolio",
            variable=self._var, font=FONT_BODY,
        ).pack(pady=8)

        _label(center,
               "If unchecked, the AI will only rebalance your existing positions.",
               font=FONT_SMALL, text_color=COLOR_MUTED, anchor="center").pack(pady=(4, 0))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=24, pady=24)
        footer.grid_columnconfigure(1, weight=1)
        _back_btn(footer, self.app).grid(row=0, column=0, sticky="w")
        _btn(footer, "Continue  →", command=self._continue, width=140,
             fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER).grid(
            row=0, column=2, sticky="e")

    def on_show(self):
        self._var.set(self.app.session.get("rec_new_stocks", False))

    def _continue(self):
        self.app.session["rec_new_stocks"] = self._var.get()
        self.app.goto("industries")


# ---------------------------------------------------------------------------
# Page 5 - Investment preferences (industries + countries)
# ---------------------------------------------------------------------------

def _pref_block(parent, label_text: str, hint: str) -> tuple:
    """
    Build a labelled text-input block with a 'Save as Default' button.
    Returns (textbox_widget, save_btn_widget).
    """
    block = ctk.CTkFrame(parent, fg_color=COLOR_ENTRY, corner_radius=6)
    block.pack(fill="x", padx=0, pady=(0, 12))
    block.grid_columnconfigure(0, weight=1)

    # Header row: label + save button
    hdr = ctk.CTkFrame(block, fg_color="transparent")
    hdr.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 2))
    hdr.grid_columnconfigure(0, weight=1)

    _label(hdr, label_text, font=FONT_BTN, text_color=COLOR_BRAND).grid(
        row=0, column=0, sticky="w")

    save_btn = _btn(hdr, "💾 Save as Default", command=lambda: None,
                    width=150)
    save_btn.grid(row=0, column=1, sticky="e", padx=(8, 0))

    _label(block, hint, font=FONT_SMALL, text_color=COLOR_MUTED,
           wraplength=680).grid(row=1, column=0, sticky="w", padx=12, pady=(0, 4))

    txt = ctk.CTkTextbox(block, font=FONT_BODY, height=72)
    txt.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 12))

    return txt, save_btn


class IndustriesPage(WizardPage):
    NAME = "industries"

    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        _label(self, "Investment Preferences", font=FONT_HEADING,
               text_color=COLOR_BRAND).grid(
            row=0, column=0, sticky="w", padx=32, pady=(20, 8))

        scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        scroll.grid(row=1, column=0, sticky="nsew", padx=32, pady=4)
        scroll.grid_columnconfigure(0, weight=1)

        inner = ctk.CTkFrame(scroll, fg_color="transparent")
        inner.pack(fill="x")

        self._ind_txt, self._ind_save = _pref_block(
            inner,
            "Target Industries",
            "Sectors or industries you prefer, e.g. Technology, Healthcare, Renewable Energy "
            "(optional, treated as a soft preference).",
        )
        self._ind_save.configure(command=lambda: self._save_field(
            "industries", self._ind_txt, self._ind_save))

        self._ctr_txt, self._ctr_save = _pref_block(
            inner,
            "Target Countries",
            "Countries or regions you want exposure to, e.g. Sweden, USA, Europe "
            "(optional, treated as a soft preference).",
        )
        self._ctr_save.configure(command=lambda: self._save_field(
            "countries", self._ctr_txt, self._ctr_save))

        self._ast_txt, self._ast_save = _pref_block(
            inner,
            "Asset Types",
            "Types of assets you prefer, e.g. Stocks, ETF, Bonds, REITs "
            "(optional, treated as a soft preference).",
        )
        self._ast_save.configure(command=lambda: self._save_field(
            "asset_types", self._ast_txt, self._ast_save))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=24, pady=14)
        footer.grid_columnconfigure(1, weight=1)
        _back_btn(footer, self.app).grid(row=0, column=0, sticky="w")
        _btn(footer, "Continue  →", command=self._continue, width=140,
             fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER).grid(
            row=0, column=2, sticky="e")

    def on_show(self):
        defaults = _load_defaults()
        for key, txt in [
            ("industries", self._ind_txt),
            ("countries", self._ctr_txt),
            ("asset_types", self._ast_txt),
        ]:
            txt.delete("1.0", "end")
            value = self.app.session.get(key)
            if value is None:
                value = defaults.get(key, "")
            txt.insert("1.0", value)

    def _save_field(self, key: str, txt: ctk.CTkTextbox, btn: ctk.CTkButton):
        text = txt.get("1.0", "end").strip()
        defaults = _load_defaults()
        defaults[key] = text
        _save_defaults(defaults)
        btn.configure(text="✓ Saved!", fg_color=COLOR_SUCCESS)
        self.after(1500, lambda: btn.configure(text="💾 Save as Default",
                                               fg_color=COLOR_BUTTON))

    def _continue(self):
        self.app.session["industries"]  = self._ind_txt.get("1.0", "end").strip()
        self.app.session["countries"]   = self._ctr_txt.get("1.0", "end").strip()
        self.app.session["asset_types"] = self._ast_txt.get("1.0", "end").strip()
        self.app.goto("riskprofile")


# ---------------------------------------------------------------------------
# Page 6 - Risk profile
# ---------------------------------------------------------------------------

RISK_PROFILES = ["Conservative", "Moderate", "Aggressive"]

RISK_DESCRIPTIONS = {
    "Conservative": "Focus on capital preservation. Prefer stable, dividend-paying stocks and bonds. Avoid high volatility.",
    "Moderate":     "Balanced approach. Accept some volatility in exchange for reasonable growth.",
    "Aggressive":   "Maximise growth. Accept high volatility and short-term losses for long-term gains.",
}


class RiskProfilePage(WizardPage):
    NAME = "riskprofile"

    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        _label(self, "Risk Profile", font=FONT_HEADING,
               text_color=COLOR_BRAND).grid(
            row=0, column=0, sticky="w", padx=32, pady=(24, 8))

        inner = ctk.CTkFrame(self, fg_color=COLOR_ENTRY, corner_radius=6)
        inner.grid(row=1, column=0, sticky="ew", padx=32, pady=4)
        inner.grid_columnconfigure(0, weight=1)

        self._var = ctk.StringVar(value="Moderate")

        for profile in RISK_PROFILES:
            row_frame = ctk.CTkFrame(inner, fg_color="transparent")
            row_frame.pack(fill="x", padx=16, pady=6)

            rb = ctk.CTkRadioButton(
                row_frame, text=profile,
                variable=self._var, value=profile,
                font=FONT_BODY,
                command=self._update_desc,
            )
            rb.pack(side="left")

        self._desc_lbl = _label(inner, RISK_DESCRIPTIONS["Moderate"],
                                font=FONT_SMALL, text_color=COLOR_MUTED,
                                anchor="w", wraplength=700)
        self._desc_lbl.pack(fill="x", padx=16, pady=(4, 16))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=24, pady=14)
        footer.grid_columnconfigure(1, weight=1)
        _back_btn(footer, self.app).grid(row=0, column=0, sticky="w")
        _btn(footer, "Continue  →", command=self._continue, width=140,
             fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER).grid(
            row=0, column=2, sticky="e")

    def _update_desc(self):
        self._desc_lbl.configure(text=RISK_DESCRIPTIONS.get(self._var.get(), ""))

    def on_show(self):
        self._var.set(self.app.session.get("risk_profile", "Moderate"))
        self._update_desc()

    def _continue(self):
        self.app.session["risk_profile"] = self._var.get()
        self.app.goto("budget")


# ---------------------------------------------------------------------------
# Page 7 - Budget & currency
# ---------------------------------------------------------------------------

CURRENCIES = [
    "AED", "AUD", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "EUR", "GBP",
    "HKD", "HUF", "IDR", "ILS", "INR", "JPY", "KRW", "MXN", "MYR", "NOK",
    "NZD", "PHP", "PLN", "RON", "RUB", "SAR", "SEK", "SGD", "THB", "TRY",
    "TWD", "USD", "ZAR",
]


class BudgetPage(WizardPage):
    NAME = "budget"

    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        _label(self, "Budget & Currency", font=FONT_HEADING,
               text_color=COLOR_BRAND).grid(
            row=0, column=0, sticky="w", padx=32, pady=(24, 8))

        inner = ctk.CTkFrame(self, fg_color=COLOR_ENTRY, corner_radius=6)
        inner.grid(row=1, column=0, sticky="ew", padx=32, pady=4)
        inner.grid_columnconfigure(1, weight=1)

        _label(inner, "Base currency:", font=FONT_BODY).grid(
            row=0, column=0, sticky="w", padx=16, pady=(20, 6))
        self._curr_var = ctk.StringVar(value="SEK")
        # CTkComboBox = dropdown list + free typing for unlisted currencies
        ctk.CTkComboBox(inner, values=CURRENCIES, variable=self._curr_var,
                        width=140, font=FONT_BODY).grid(
            row=0, column=1, sticky="w", padx=8, pady=(20, 6))

        _label(inner, "Additional cash budget:", font=FONT_BODY).grid(
            row=1, column=0, sticky="w", padx=16, pady=6)
        self._budget_entry = ctk.CTkEntry(inner, width=160, font=FONT_BODY,
                                          placeholder_text="0")
        self._budget_entry.grid(row=1, column=1, sticky="w", padx=8, pady=6)

        _label(inner,
               "Enter 0 or leave blank to rebalance within existing holdings only.\n"
               "A positive amount makes cash available for new purchases.\n"
               "Currency: pick from the list or type any 3-letter ISO code (e.g. SGD, BDT).",
               font=FONT_SMALL, text_color=COLOR_MUTED,
               wraplength=560).grid(row=2, column=0, columnspan=2,
                                    sticky="w", padx=16, pady=(0, 16))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=24, pady=14)
        footer.grid_columnconfigure(1, weight=1)
        _back_btn(footer, self.app).grid(row=0, column=0, sticky="w")
        _btn(footer, "Continue  →", command=self._continue, width=140,
             fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER).grid(
            row=0, column=2, sticky="e")

    def on_show(self):
        self._curr_var.set(self.app.session.get("base_currency", "SEK"))
        self._budget_entry.delete(0, "end")
        budget = self.app.session.get("budget", 0)
        if budget:
            self._budget_entry.insert(0, str(budget))

    def _continue(self):
        self.app.session["base_currency"] = self._curr_var.get()
        try:
            self.app.session["budget"] = float(self._budget_entry.get().strip() or "0")
        except ValueError:
            self.app.session["budget"] = 0.0
        self.app.goto("model")


# ---------------------------------------------------------------------------
# Page 8 - AI model selection
# ---------------------------------------------------------------------------

class ModelPage(WizardPage):
    NAME = "model"

    def _build(self):
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        _label(self, "Choose AI Model", font=FONT_HEADING,
               text_color=COLOR_BRAND).grid(
            row=0, column=0, sticky="w", padx=32, pady=(24, 8))

        inner = ctk.CTkFrame(self, fg_color=COLOR_ENTRY, corner_radius=6)
        inner.grid(row=1, column=0, sticky="ew", padx=32, pady=4)
        inner.grid_columnconfigure(1, weight=1)

        _label(inner, "Gemini model:", font=FONT_BODY).grid(
            row=0, column=0, sticky="w", padx=16, pady=(20, 8))

        self._model_var = ctk.StringVar(value=fe.DEFAULT_MODEL)
        self._model_menu = ctk.CTkOptionMenu(inner, values=fe.MODELS,
                                             variable=self._model_var,
                                             width=220, font=FONT_BODY)
        self._model_menu.grid(row=0, column=1, sticky="w", padx=8, pady=(20, 8))
        self._models_loaded = False

        _label(inner, f"{fe.DEFAULT_MODEL} is the recommended default - fast and capable.",
               font=FONT_SMALL, text_color=COLOR_MUTED).grid(
               row=1, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 20))

        # Optional free-text instructions passed straight to the AI.
        notes = ctk.CTkFrame(self, fg_color=COLOR_ENTRY, corner_radius=6)
        notes.grid(row=2, column=0, sticky="nsew", padx=32, pady=(12, 4))
        notes.grid_columnconfigure(0, weight=1)
        notes.grid_rowconfigure(2, weight=1)
        _label(notes, "Additional instructions (optional)", font=FONT_BODY).grid(
            row=0, column=0, sticky="w", padx=16, pady=(16, 2))
        _label(notes, "Anything else the AI should consider, e.g. \"Don't sell my Volvo shares\", "
                      "\"I want to reduce US exposure\" or \"Avoid tobacco and weapons\".",
               font=FONT_SMALL, text_color=COLOR_MUTED, wraplength=700).grid(
            row=1, column=0, sticky="w", padx=16, pady=(0, 6))
        self._notes_txt = ctk.CTkTextbox(notes, font=FONT_BODY, height=110, wrap="word")
        self._notes_txt.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 16))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=3, column=0, sticky="ew", padx=24, pady=14)
        footer.grid_columnconfigure(1, weight=1)
        _back_btn(footer, self.app).grid(row=0, column=0, sticky="w")
        _btn(footer, "✨  Start Analysis", command=self._start,
             width=180, fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER).grid(
             row=0, column=2, sticky="e")

    def on_show(self):
        self._model_var.set(self.app.session.get("model", fe.DEFAULT_MODEL))
        if not self._models_loaded:
            # Add any other models available on this API key (in the background).
            def _load():
                choices = fe.list_model_choices()
                self.after(0, lambda: self._set_model_choices(choices))
            threading.Thread(target=_load, daemon=True).start()

    def _set_model_choices(self, choices: list[str]):
        if choices:
            self._models_loaded = True
            self._model_menu.configure(values=choices)

    def on_reset(self):
        self._notes_txt.delete("1.0", "end")

    def _start(self):
        self.app.session["model"] = self._model_var.get()
        self.app.session["extra_instructions"] = self._notes_txt.get("1.0", "end").strip()
        self.app.goto("result")


# ---------------------------------------------------------------------------
# Page 9 - Results
# ---------------------------------------------------------------------------

DISCLAIMER = "Not financial advice. AI output can be wrong - verify prices and tickers before trading."

_REPORTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports")


class ResultPage(WizardPage):
    NAME = "result"

    def _build(self):
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # --- Header ---
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew", padx=24, pady=(14, 4))
        hdr.grid_columnconfigure(1, weight=1)
        _label(hdr, "AI Recommendation", font=FONT_HEADING,
               text_color=COLOR_BRAND).grid(row=0, column=0, sticky="w")
        self._status_lbl = _label(hdr, "", font=FONT_SMALL, text_color=COLOR_MUTED)
        self._status_lbl.grid(row=0, column=1, sticky="e", padx=8)

        # --- Pinned trades panel: the exact SELL / BUY actions, always visible ---
        self._trades_panel = ctk.CTkFrame(self, fg_color=COLOR_ENTRY, corner_radius=6,
                                          border_width=1, border_color=COLOR_BRAND)
        self._trades_panel.grid(row=1, column=0, sticky="ew", padx=24, pady=4)
        self._trades_panel.grid_columnconfigure(0, weight=1)
        _label(self._trades_panel, "Recommended trades", font=FONT_BTN,
               text_color=COLOR_BRAND).grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))
        self._trades_box = ctk.CTkTextbox(
            self._trades_panel, font=FONT_MONO, wrap="word", height=60,
            fg_color=COLOR_ENTRY, border_width=0, activate_scrollbars=True,
        )
        self._trades_box.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 6))
        tb = self._trades_box._textbox
        tb.tag_configure("sell", foreground="#ff7675", font=("Consolas", 12, "bold"))
        tb.tag_configure("buy",  foreground=COLOR_BRAND, font=("Consolas", 12, "bold"))
        tb.tag_configure("hold", foreground=COLOR_MUTED, font=("Consolas", 12, "bold"))
        tb.tag_configure("txt",  foreground=COLOR_TEXT)
        tb.tag_configure("muted", foreground=COLOR_MUTED)
        self._trades_box.configure(state="disabled")
        self._trades_panel.grid_remove()

        # --- Unified conversation box (recommendation + chat in one scrollable view) ---
        self._conversation_box = ctk.CTkTextbox(
            self, font=FONT_BODY, wrap="word",
            fg_color=COLOR_ENTRY, corner_radius=6,
        )
        self._conversation_box.grid(row=2, column=0, sticky="nsew", padx=24, pady=4)
        self._conversation_box.configure(state="disabled")
        self._conversation_box._textbox.tag_configure("rec_txt",  foreground=COLOR_TEXT, font=FONT_MONO)
        self._conversation_box._textbox.tag_configure("user_lbl", foreground="#82b1ff", font=("Arial", 12, "bold"))
        self._conversation_box._textbox.tag_configure("user_txt", foreground=COLOR_TEXT)
        self._conversation_box._textbox.tag_configure("ai_lbl",   foreground=COLOR_BRAND, font=("Arial", 12, "bold"))
        self._conversation_box._textbox.tag_configure("ai_txt",   foreground=COLOR_TEXT)

        # --- Chat input ---
        chat_input = ctk.CTkFrame(self, fg_color="transparent")
        chat_input.grid(row=3, column=0, sticky="ew", padx=24, pady=(0, 4))
        chat_input.grid_columnconfigure(0, weight=1)

        self._chat_entry = ctk.CTkEntry(
            chat_input,
            placeholder_text="Ask about the recommendations… e.g. 'I'd rather keep AAPL, what else could I sell?'",
            font=FONT_BODY, height=36,
        )
        self._chat_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._chat_entry.bind("<Return>", lambda _: self._send_chat())
        self._chat_entry.configure(state="disabled")

        self._send_btn = _btn(chat_input, "Send", command=self._send_chat, width=80, state="disabled",
                              fg_color=COLOR_BRAND, hover_color=COLOR_BRAND_HOVER)
        self._send_btn.grid(row=0, column=1)

        # --- Footer ---
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=4, column=0, sticky="ew", padx=24, pady=14)

        self._save_btn = _btn(footer, "💾  Save", command=self._save,
                               width=110, state="disabled")
        self._save_btn.pack(side="left", padx=(0, 8))

        self._rethink_btn = _btn(footer, "🔄  Rethink", command=self._rethink,
                                  width=120, state="disabled")
        self._rethink_btn.pack(side="left", padx=(0, 8))

        _btn(footer, "↺  Restart", command=self.app.restart,
             width=110, fg_color=COLOR_DANGER, hover_color=COLOR_DANGER_HOVER).pack(side="right")

        _label(footer, DISCLAIMER, font=FONT_SMALL, text_color=COLOR_MUTED,
               anchor="center", wraplength=380).pack(side="left", expand=True, fill="x", padx=8)

        # Internal chat state
        self._snapshot: str = ""
        self._situation_report: str = ""
        self._initial_recommendation: str = ""
        self._chat_history: list[dict] = []

    def on_show(self):
        self._status_lbl.configure(text="Fetching live prices…")
        self._save_btn.configure(state="disabled")
        self._rethink_btn.configure(state="disabled")
        self._clear_chat()
        threading.Thread(target=self._run_analysis, daemon=True).start()

    def on_reset(self):
        self._status_lbl.configure(text="")
        self._clear_chat()

    # ------------------------------------------------------------------
    # Analysis pipeline
    # ------------------------------------------------------------------

    def _run_analysis(self):
        s = self.app.session
        positions    = s.get("positions", [])
        base_cur     = s.get("base_currency", "SEK")
        industries   = s.get("industries", "")
        countries    = s.get("countries", "")
        asset_types  = s.get("asset_types", "")
        risk_profile = s.get("risk_profile", "Moderate")
        budget       = s.get("budget", 0.0)
        rec_new      = s.get("rec_new_stocks", False)
        model        = s.get("model", fe.DEFAULT_MODEL)
        extra        = s.get("extra_instructions", "")

        self.after(0, lambda: self._status_lbl.configure(text="Fetching live prices…"))
        try:
            enriched = fe.enrich_portfolio(positions, base_cur) if positions else []
        except Exception as exc:
            self.after(0, lambda: self._show_error(f"Price fetch error: {exc}"))
            return

        # Show the holdings / allocation summary while the AI is thinking.
        snapshot = fe.build_portfolio_snapshot(enriched, base_cur)
        self.after(0, lambda: self._show_snapshot(snapshot))

        self._situation_report = fe.build_situation_report(
            enriched_portfolio=enriched,
            industries=industries,
            budget=budget,
            base_currency=base_cur,
            countries=countries,
            asset_types=asset_types,
            risk_profile=risk_profile,
            extra_instructions=extra,
        )

        self.after(0, lambda: self._status_lbl.configure(text="Asking AI…"))
        result = fe.get_optimizer_recommendation(
            enriched_portfolio=enriched,
            industries=industries,
            countries=countries,
            asset_types=asset_types,
            risk_profile=risk_profile,
            budget=budget,
            base_currency=base_cur,
            rec_new_stocks=rec_new,
            preferred_model=model,
            extra_instructions=extra,
        )
        self.after(0, lambda: self._show_result(result))

    def _show_result(self, text: str):
        self._initial_recommendation = text
        self._status_lbl.configure(text="Done.")
        self._save_btn.configure(state="normal")
        self._rethink_btn.configure(state="normal")
        self._chat_entry.configure(state="normal")
        self._send_btn.configure(state="normal")
        self._show_trades(text)
        # Recommendation first, portfolio details underneath, then the chat.
        self._conversation_box.configure(state="normal")
        self._conversation_box.delete("1.0", "end")
        self._conversation_box._textbox.insert("end", "AI\n", "ai_lbl")
        self._conversation_box._textbox.insert("end", text + "\n", "rec_txt")
        if self._snapshot:
            self._conversation_box._textbox.insert("end", "\n" + self._snapshot + "\n", "rec_txt")
        self._conversation_box.configure(state="disabled")
        self._append_chat_msg("ai", "Analysis complete. Ask me anything about the recommendations above.")
        # Start at the top so the recommendation is what you see first.
        self._conversation_box._textbox.see("1.0")

    def _show_trades(self, text: str):
        """Fill the pinned trades panel (hidden if the text isn't a recommendation)."""
        trades = fe.extract_trades(text)
        if not trades:
            self._hide_trades()
            return
        box = self._trades_box
        box.configure(state="normal")
        box.delete("1.0", "end")
        tb = box._textbox
        lines = 0
        for t in trades["sells"]:
            tb.insert("end", "SELL  ", "sell"); tb.insert("end", t + "\n", "txt"); lines += 1
        for t in trades["buys"]:
            tb.insert("end", "BUY   ", "buy"); tb.insert("end", t + "\n", "txt"); lines += 1
        if not trades["sells"] and not trades["buys"]:
            tb.insert("end", "No trades - keep everything as it is.\n", "txt"); lines += 1
        if trades["holds"]:
            tb.insert("end", "HOLD  ", "hold")
            tb.insert("end", ", ".join(trades["holds"]) + "\n", "muted"); lines += 1
        if trades["net"]:
            tb.insert("end", f"Cash left over: {trades['net']}", "muted"); lines += 1
        box.configure(state="disabled")
        # Fit the content (long lines wrap, so allow some slack); scroll beyond 9 lines.
        box.configure(height=min(max(lines, 1), 9) * 20 + 12)
        self._trades_panel.grid()

    def _hide_trades(self):
        self._trades_panel.grid_remove()
        self._trades_box.configure(state="normal")
        self._trades_box.delete("1.0", "end")
        self._trades_box.configure(state="disabled")

    def _show_snapshot(self, snapshot: str):
        self._snapshot = snapshot
        self._conversation_box.configure(state="normal")
        self._conversation_box.delete("1.0", "end")
        self._conversation_box._textbox.insert("end", snapshot + "\n", "rec_txt")
        self._conversation_box.configure(state="disabled")

    def _show_error(self, msg: str):
        self._conversation_box.configure(state="normal")
        self._conversation_box.delete("1.0", "end")
        self._conversation_box._textbox.insert("end", f"Error:\n\n{msg}")
        self._conversation_box.configure(state="disabled")
        self._status_lbl.configure(text="Failed.")
        self._rethink_btn.configure(state="normal")

    def _clear_conversation(self):
        self._conversation_box.configure(state="normal")
        self._conversation_box.delete("1.0", "end")
        self._conversation_box.configure(state="disabled")

    # ------------------------------------------------------------------
    # Chat helpers
    # ------------------------------------------------------------------

    def _clear_chat(self):
        self._chat_history = []
        self._initial_recommendation = ""
        self._situation_report = ""
        self._snapshot = ""
        self._hide_trades()
        self._clear_conversation()
        self._chat_entry.configure(state="disabled")
        self._send_btn.configure(state="disabled")

    def _append_chat_msg(self, role: str, text: str):
        self._conversation_box.configure(state="normal")
        existing = self._conversation_box._textbox.get("1.0", "end-1c")
        if existing:
            self._conversation_box._textbox.insert("end", "\n")
        if role == "user":
            self._conversation_box._textbox.insert("end", "You\n", "user_lbl")
            self._conversation_box._textbox.insert("end", text + "\n", "user_txt")
        else:
            self._conversation_box._textbox.insert("end", "AI\n", "ai_lbl")
            self._conversation_box._textbox.insert("end", text + "\n", "ai_txt")
        self._conversation_box.configure(state="disabled")
        self._conversation_box._textbox.see("end")

    def _send_chat(self):
        msg = self._chat_entry.get().strip()
        if not msg or not self._situation_report:
            return
        model = self.app.session.get("model", fe.DEFAULT_MODEL)
        self._chat_entry.delete(0, "end")
        self._chat_entry.configure(state="disabled")
        self._send_btn.configure(state="disabled")
        self._append_chat_msg("user", msg)
        threading.Thread(target=self._run_chat, args=(msg, model), daemon=True).start()

    def _run_chat(self, user_message: str, model: str):
        reply = fe.chat_about_recommendation(
            situation_report=self._situation_report,
            initial_recommendation=self._initial_recommendation,
            chat_history=self._chat_history,
            user_message=user_message,
            preferred_model=model,
        )
        self._chat_history.append({"role": "user", "text": user_message})
        self._chat_history.append({"role": "model", "text": reply})
        self.after(0, lambda: self._on_chat_reply(reply))

    def _on_chat_reply(self, reply: str):
        self._append_chat_msg("ai", reply)
        self._chat_entry.configure(state="normal")
        self._send_btn.configure(state="normal")
        self._chat_entry.focus()

    # ------------------------------------------------------------------
    # Button actions
    # ------------------------------------------------------------------

    def _save(self):
        rec = self._initial_recommendation.strip()
        if not rec:
            return
        parts = [rec]
        if self._snapshot:
            parts.append(self._snapshot)
        if self._chat_history:
            chat = ["FOLLOW-UP CHAT", "--------------"]
            for msg in self._chat_history:
                who = "You" if msg["role"] == "user" else "AI"
                chat.append(f"{who}: {msg['text'].strip()}\n")
            parts.append("\n".join(chat).rstrip())
        parts.append(DISCLAIMER)
        text = "\n\n".join(parts) + "\n"

        os.makedirs(_REPORTS_DIR, exist_ok=True)
        date_str = datetime.now().strftime("%Y-%m-%d")
        path = os.path.join(_REPORTS_DIR, f"{date_str}.txt")
        n = 1
        while os.path.exists(path):
            path = os.path.join(_REPORTS_DIR, f"{date_str} ({n}).txt")
            n += 1
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            messagebox.showinfo("Saved", f"Report saved to:\n{path}")
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc))

    def _rethink(self):
        self._save_btn.configure(state="disabled")
        self._rethink_btn.configure(state="disabled")
        self._status_lbl.configure(text="Retrying…")
        self._clear_chat()
        threading.Thread(target=self._run_analysis, daemon=True).start()


# ---------------------------------------------------------------------------
# Helper - loading dialog shown during image scan
# ---------------------------------------------------------------------------

class _ProgressDialog(ctk.CTkToplevel):
    def __init__(self, parent, message: str):
        super().__init__(parent)
        self.title("")
        self.geometry("300x100")
        self.resizable(False, False)
        self.grab_set()
        self.configure(fg_color=COLOR_PANEL)
        ctk.CTkLabel(self, text=message, font=FONT_BODY).pack(
            expand=True, fill="both", padx=20, pady=20)
        self.update()

    def close(self):
        self.grab_release()
        self.destroy()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("AI Portfolio Optimizer starting…", flush=True)
    app = App()
    app.mainloop()
    print("AI Portfolio Optimizer closed.", flush=True)
