# Copyright (C) 2025 Araten & Marigold
#
# This file is part of Edgeware++.
#
# Edgeware++ is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Edgeware++ is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with Edgeware++.  If not, see <https://www.gnu.org/licenses/>.\n
"""
Corruption Bar — A floating, borderless bar at the top-center of the screen showing:
- Corruption level (1-N) as text, where N depends on the pack's mood count
- XP progress bar — fills toward next level
- Dynamic color gradient — blue (early) → orange (mid) → red (late) → black (max)
- Always visible when enabled (fade-out disabled to prevent disappearing)
"""

import colorsys
import logging
from threading import Thread
from tkinter import Frame, Label, Toplevel, Canvas, TclError, Button

from config.settings import Settings
from state import State

# Dynamic max level — overridden at runtime by the AI controller
DYNAMIC_MAX_LEVEL = None


def get_level_color(level: int, max_level: int) -> str:
    """Compute a hex color for the given level using HSV interpolation.
    
    Gradient: Blue (early) → Teal → Green → Yellow → Orange → Red → Dark Red → Black (max).
    Works for any number of levels (4 to 100+).
    """
    if max_level <= 1:
        return "#4a90d9"
    
    # Progress ratio: 0.0 at level 1, 1.0 at max_level
    ratio = (level - 1) / max(max_level - 1, 1)
    
    # HSV color stops (hue 0-1, saturation 0-1, value 0-1):
    # Blue → Teal → Green → Yellow → Orange → Red → Dark Red → Black
    stops = [
        (0.0, 0.58, 1.0, 1.0),    # Blue
        (0.12, 0.58, 0.71, 1.0),  # Teal
        (0.25, 0.6, 0.78, 1.0),   # Green
        (0.38, 0.7, 0.83, 1.0),   # Yellow
        (0.08, 0.8, 0.94, 1.0),   # Orange
        (0.0, 0.69, 0.82, 1.0),   # Red
        (0.0, 0.7, 0.63, 1.0),    # Dark Red
        (0.0, 0.7, 0.19, 1.0),    # Black-ish
    ]
    
    # Find the two stops to interpolate between
    stop_index = ratio * (len(stops) - 1)
    lower_idx = int(stop_index)
    upper_idx = min(lower_idx + 1, len(stops) - 1)
    t = stop_index - lower_idx
    
    lower = stops[lower_idx]
    upper = stops[upper_idx]
    
    # Interpolate HSV
    h = lower[0] + t * (upper[0] - lower[0])
    s = lower[1] + t * (upper[1] - lower[1])
    v = lower[2] + t * (upper[2] - lower[2])
    
    # Convert to RGB then hex
    r, g, b = colorsys.hsv_to_rgb(h, s, v)
    return f"#{int(r*255):02x}{int(g*255):02x}{int(b*255):02x}"


class CorruptionBar:
    """Floating corruption progress bar."""

    def __init__(self, root: Toplevel, settings: Settings, state: State) -> None:
        self.settings = settings
        self.state = state
        self.root = root
        self.last_level = state.corruption_level
        self.last_xp = 0
        self.visible = True
        self._max_level = None  # Set by main loop from AI controller's max_corruption_level

        # Bar dimensions
        self.bar_width = 300
        self.bar_height = 40
        self.padding = 10

        # Create the bar window
        self.window = Toplevel(root)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)

        # Frame for layout
        self.frame = Frame(self.window, bg="#1a1a1a", padx=self.padding, pady=5)
        self.frame.pack(fill="both", expand=True)

        # L62: level controls — ◀ (back, AI-consented), ⏸/▶ (XP pause), ▶
        # (forward, AI-consented). Packed left of everything; visibility +
        # dimming are re-evaluated in _update_loop every 500ms (the bar's
        # existing heartbeat — no extra timer).
        lc_font = ("Helvetica", 11, "bold")
        lc_kw = dict(
            bg="#3a3a3a",
            fg="#cccccc",
            activebackground="#5a5a5a",
            activeforeground="#ffffff",
            font=lc_font,
            width=3,
            highlightthickness=0,
            bd=1,
            relief="raised",
        )
        self.prev_btn = Button(self.frame, text="◀", **lc_kw)
        self.pause_btn = Button(self.frame, text="⏸", **lc_kw)
        self.next_btn = Button(self.frame, text="▶", **lc_kw)
        self.prev_btn.config(command=self._on_prev)
        self.pause_btn.config(command=self._on_pause)
        self.next_btn.config(command=self._on_next)

        # Level text
        self.level_label = Label(
            self.frame,
            text=f"Level {self.last_level}",
            fg="white",
            bg="#1a1a1a",
            font=("Helvetica", 14, "bold"),
        )
        self.level_label.pack(side="left")

        # L62: pack the level controls to the LEFT of the level label. Using
        # `before=self.level_label` guarantees the ◀ ⏸ ▶ cluster stays at the
        # left edge no matter how often the 500ms heartbeat forgets/re-packs
        # them (a bare re-pack would append them to the right).
        self.prev_btn.pack(side="left", before=self.level_label, padx=(0, 1))
        self.pause_btn.pack(side="left", before=self.level_label, padx=1)
        self.next_btn.pack(side="left", before=self.level_label, padx=(1, 8))

        # XP progress bar (Canvas for custom drawing)
        self.progress_canvas = Canvas(
            self.frame,
            width=self.bar_width,
            height=16,
            bg="#2a2a2a",
            highlightthickness=0,
        )
        self.progress_canvas.pack(side="left", padx=10)
        self.progress_bar_rect = self.progress_canvas.create_rectangle(
            2, 2, self.bar_width - 2, 12, fill="#4a90d9", outline=""
        )

        # XP text
        self.xp_label = Label(
            self.frame,
            text=f"XP: 0/15",
            fg="#ccc",
            bg="#1a1a1a",
            font=("Helvetica", 10),
        )
        self.xp_label.pack(side="left")

        # Cum override buttons — "Close!" and "Cumming!"
        self._close_active = False
        self._cumming_active = False
        self.close_btn = Button(
            self.frame,
            text="Close!",
            bg="#3a3a3a",
            fg="#ff9999",
            activebackground="#5a5a5a",
            activeforeground="#ff9999",
            font=("Helvetica", 9, "bold"),
            width=6,
            command=self._toggle_close,
        )
        self.close_btn.pack(side="left", padx=(10, 2))

        self.cumming_btn = Button(
            self.frame,
            text="Cumming!",
            bg="#3a3a3a",
            fg="#ff66aa",
            activebackground="#5a5a5a",
            activeforeground="#ff66aa",
            font=("Helvetica", 9, "bold"),
            width=7,
            command=self._toggle_cumming,
        )
        self.cumming_btn.pack(side="left", padx=2)

        # Button visibility — controlled by config
        self._update_button_visibility()

        # Position at top-center
        self._position_bar()

        # Show immediately
        self.window.deiconify()

        # Start update loop via Tk after()
        self._update_loop()

    def _position_bar(self) -> None:
        """Position bar at top-center of primary monitor.

        L62: center on the frame's ACTUAL requested width (buttons + labels +
        bar) instead of the hardcoded 300px — the bar was drifting off-center
        once the cum/level buttons made it wider than the progress canvas.
        """
        try:
            self.frame.update_idletasks()
            actual_w = max(self.frame.winfo_reqwidth(), self.bar_width + self.padding * 2)
            sw = self.root.winfo_screenwidth()
            x = max(0, (sw - actual_w) // 2)
            self.window.geometry(f"+{x}+5")
        except Exception:
            self.window.geometry(f"+{self.bar_width // 2}+5")

    def update(self, xp: int = 0, level: int = 0) -> None:
        """Update the bar with current XP and level."""
        max_level = self._max_level if self._max_level else 16
        current_level = max(1, min(level if level else self.state.corruption_level, max_level))
        current_xp = xp if xp else getattr(self.state, "corruption_xp", 0)

        # Check if level changed — flash effect
        level_changed = current_level != self.last_level
        if level_changed:
            self.last_level = current_level
            self._flash_effect()

        # Make sure it's visible
        self._show()

        # Update visual — use dynamic color
        color = get_level_color(current_level, max_level)

        # Pack mode: the pack's corruption.json owns the path — show the
        # vanilla trigger's progress (time/popups/launches) instead of XP.
        if not getattr(self.settings, "ai_dynamic_corruption", True):
            try:
                from features.corruption import corruption_level_progress
                progress = max(0.0, min(corruption_level_progress(self.settings, self.state), 1.0))
            except Exception:
                progress = 0.0
            trigger = getattr(self.settings, "corruption_trigger", "Timed")
            if trigger == "Script":
                self.xp_label.config(text="Pack mode (Script trigger)")
            elif trigger == "Popup":
                self.xp_label.config(text=f"Pack mode: {self.state.corruption_popup_number}/{self.settings.corruption_popups} popups")
            elif trigger == "Launch":
                self.xp_label.config(text=f"Pack mode: {self.state.corruption_launches_number} launches")
            else:
                self.xp_label.config(text="Pack mode: timed")
            self.level_label.config(text=f"Level {current_level}/{max_level}", fg=color)
            fill_width = int((self.bar_width - 4) * progress)
            self.progress_canvas.coords(self.progress_bar_rect, 2, 2, 2 + fill_width, 12)
            self.progress_canvas.itemconfig(self.progress_bar_rect, fill=color)
            return

        # XP threshold: import from ai_controller to avoid duplication
        try:
            from ai_controller import get_xp_threshold
            mode = getattr(self.settings, "ai_xp_escalation_mode", "escalating")
            growth_factor = getattr(self.settings, "ai_xp_growth_factor", 12)
            threshold = get_xp_threshold(current_level, max_level, mode, growth_factor)
        except ImportError:
            # Fallback: basic exponential if ai_controller not yet imported
            threshold = max(int(15 * (1.35 ** ((current_level - 1) / max(max_level - 1, 1)))), 10)

        # XP progress (clamped 0-100%)
        progress = min(current_xp / threshold, 1.0) if threshold > 0 else 0

        # Update level text
        self.level_label.config(text=f"Level {current_level}/{max_level}", fg=color)

        # Update progress bar
        fill_width = int((self.bar_width - 4) * progress)
        self.progress_canvas.coords(self.progress_bar_rect, 2, 2, 2 + fill_width, 12)
        self.progress_canvas.itemconfig(self.progress_bar_rect, fill=color)

        # Update XP text
        self.xp_label.config(text=f"XP: {current_xp}/{threshold}")

    def _show(self) -> None:
        """Make the bar visible."""
        if not self.visible:
            self.visible = True
            self.window.deiconify()
            try:
                self.window.attributes("-alpha", 1.0)
            except TclError:
                pass

    def _flash_effect(self) -> None:
        """Flash the bar when corruption level changes (non-blocking)."""
        try:
            self._flash_step(0, 6)
        except TclError:
            pass

    def _flash_step(self, step: int, total: int) -> None:
        """Recursive flash animation using Tk after()."""
        try:
            if step >= total:
                self.window.attributes("-alpha", 1.0)
                return

            if step % 2 == 0:
                self.window.attributes("-alpha", 1.0)
            else:
                self.window.attributes("-alpha", 0.3)
            self.window.update()
            self.root.after(100, lambda: self._flash_step(step + 1, total))
        except TclError:
            pass

    def _update_loop(self) -> None:
        """Periodically ensure bar is visible (no fade-out)."""
        try:
            self.window.update()
        except TclError:
            return
        self._update_level_buttons()
        self.root.after(500, self._update_loop)

    def _update_button_visibility(self) -> None:
        """Show/hide buttons based on config (called at startup)."""
        self._update_level_buttons()
        self._update_cum_buttons()

    def _update_cum_buttons(self) -> None:
        """Cum override buttons (config: Show Cum Override Buttons)."""
        enabled = getattr(self.settings, "ai_cum_override_enabled", True)
        if enabled:
            self.close_btn.pack(side="left", padx=(10, 2))
            self.cumming_btn.pack(side="left", padx=2)
        else:
            self.close_btn.pack_forget()
            self.cumming_btn.pack_forget()

    def _update_level_buttons(self) -> None:
        """L62: pack + dim the ◀ ⏸ ▶ buttons.

        - config off (ai_level_controls False) -> hidden entirely
        - ◀ disabled at level 1, ▶ at max (clamped no-ops would confuse)
        - all three dim while a move judgment is pending (re-entrancy: the
          engine ignores the click, the dim shows WHY)
        Runs on the Tk thread every 500ms via _update_loop.
        """
        if not getattr(self.settings, "ai_level_controls", True):
            for b in (self.prev_btn, self.pause_btn, self.next_btn):
                b.pack_forget()
            return

        self.prev_btn.pack(side="left", before=self.level_label, padx=(0, 1))
        self.pause_btn.pack(side="left", before=self.level_label, padx=1)
        self.next_btn.pack(side="left", before=self.level_label, padx=(1, 8))

        ai = getattr(self.state, "ai_controller", None)
        pending = bool(getattr(ai, "_level_move_pending", False))
        locked = bool(getattr(ai, "level_locked", False))
        level = self.state.corruption_level
        max_level = getattr(ai, "max_corruption_level", None) or 1

        def _dim(btn: "Button") -> None:
            btn.config(fg="#555555", activeforeground="#777777")

        for b in (self.prev_btn, self.pause_btn, self.next_btn):
            if pending:
                _dim(b)
            else:
                b.config(fg="#cccccc", activeforeground="#ffffff")

        self.prev_btn.config(state="disabled" if level <= 1 else "normal")
        self.next_btn.config(state="disabled" if level >= max_level else "normal")
        # The pause glyph reflects the live lock state; its dim still follows
        # the pending rule above.
        self.pause_btn.config(text="▶" if locked else "⏸", fg="#ffcc66" if locked else ("#555555" if pending else "#cccccc"))

    def _toggle_close(self) -> None:
        """Toggle 'Close!' state."""
        self._close_active = not self._close_active
        if self._close_active:
            # Deactivate cumming if active
            self._cumming_active = False
            self.cumming_btn.config(bg="#3a3a3a")
            self.state.cum_override_state = "close"
            self.close_btn.config(bg="#553333")
        else:
            self.state.cum_override_state = "normal"
            self.close_btn.config(bg="#3a3a3a")

    def _toggle_cumming(self) -> None:
        """Toggle 'Cumming!' state."""
        self._cumming_active = not self._cumming_active
        if self._cumming_active:
            # Deactivate close if active
            self._close_active = False
            self.close_btn.config(bg="#3a3a3a")
            self.state.cum_override_state = "cumming"
            self.cumming_btn.config(bg="#553355")
        else:
            # Check if close is still active
            if not self._close_active:
                self.state.cum_override_state = "normal"
            self.cumming_btn.config(bg="#3a3a3a")

    # ---- L62: level control button handlers (all run on the Tk thread) ----

    def _controller(self):
        """The AI controller, or None if AI mode is off (bar is dynamic-only)."""
        return getattr(self.state, "ai_controller", None)

    def _on_prev(self) -> None:
        ai = self._controller()
        if ai is None:
            return
        ai.manual_level_move("back")

    def _on_next(self) -> None:
        ai = self._controller()
        if ai is None:
            return
        ai.manual_level_move("forward")

    def _on_pause(self) -> None:
        ai = self._controller()
        if ai is None:
            return
        ai.toggle_level_lock()
        # The glyph flips on the next _update_loop tick (<=500ms); do it
        # immediately here too so the press feels instant.
        self.pause_btn.config(
            text="▶" if getattr(ai, "level_locked", False) else "⏸",
            fg="#ffcc66" if getattr(ai, "level_locked", False) else "#cccccc",
        )

    def destroy(self) -> None:
        """Destroy the bar."""
        try:
            self.window.destroy()
        except TclError:
            pass
