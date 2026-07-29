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
# along with Edgeware++.  If not, see <https://www.gnu.org/licenses/>.

"""
Corruption Bar — A floating, borderless bar at the top-center of the screen showing:
- Corruption level (1-12) as text
- XP progress bar — fills toward next level
- Color gradient — blue (L1) → orange (L6) → red (L10) → black (L12)
- Always visible when enabled (fade-out disabled to prevent disappearing)
"""

import logging
from tkinter import Frame, Label, Toplevel, Canvas, TclError

from config.settings import Settings
from state import State

# XP thresholds per level (matches ai_controller — rebalanced: faster early, slower late)
XP_THRESHOLDS = {
    1: 15, 2: 28, 3: 42, 4: 58, 5: 78, 6: 100, 7: 125, 8: 155, 9: 190, 10: 230, 11: 280,
}

# Dynamic max level — overridden at runtime by the AI controller
DYNAMIC_MAX_LEVEL = None

# Color gradient: blue → teal → green → yellow → orange → red → dark red → black
LEVEL_COLORS = {
    1: "#4a90d9",   # Blue
    2: "#48b5a0",   # Teal
    3: "#50c878",   # Green
    4: "#a8d040",   # Lime
    5: "#e8c840",   # Yellow
    6: "#f0a030",   # Orange
    7: "#e87040",   # Deep Orange
    8: "#6090e0",   # Light blue (tease phase!)
    9: "#e06040",   # Red-orange
    10: "#d04040",  # Red
    11: "#a03030",  # Dark Red
    12: "#303030",  # Black
}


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

        # Level text
        self.level_label = Label(
            self.frame,
            text=f"Level {self.last_level}",
            fg="white",
            bg="#1a1a1a",
            font=("Helvetica", 14, "bold"),
        )
        self.level_label.pack(side="left")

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
            text=f"XP: 0/{XP_THRESHOLDS.get(self.last_level, 60)}",
            fg="#ccc",
            bg="#1a1a1a",
            font=("Helvetica", 10),
        )
        self.xp_label.pack(side="left")

        # Position at top-center
        self._position_bar()

        # Show immediately
        self.window.deiconify()

        # Start update loop via Tk after()
        self._update_loop()

    def _position_bar(self) -> None:
        """Position bar at top-center of primary monitor."""
        try:
            sw = self.root.winfo_screenwidth()
            x = (sw - self.bar_width - self.padding * 2) // 2
            self.window.geometry(f"+{x}+5")
        except Exception:
            self.window.geometry(f"+{self.bar_width // 2}+5")

    def update(self, xp: int = 0, level: int = 0) -> None:
        """Update the bar with current XP and level."""
        max_level = self._max_level if self._max_level else 12
        current_level = max(1, min(level if level else self.state.corruption_level, max_level))
        current_xp = xp if xp else getattr(self.state, "corruption_xp", 0)

        # Check if level changed — flash effect
        level_changed = current_level != self.last_level
        if level_changed:
            self.last_level = current_level
            self._flash_effect()

        # Make sure it's visible
        self._show()

        # Update visual
        color = LEVEL_COLORS.get(current_level, "#4a90d9")
        threshold = XP_THRESHOLDS.get(current_level, 60)

        # XP progress (clamped 0-100%)
        progress = min(current_xp / threshold, 1.0) if threshold > 0 else 0

        # Update level text
        self.level_label.config(text=f"Level {current_level}", fg=color)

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
        self.root.after(500, self._update_loop)

    def destroy(self) -> None:
        """Destroy the bar."""
        try:
            self.window.destroy()
        except TclError:
            pass
