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
# License for more details.
#
# You should have received a copy of the GNU General Public License
# along with Edgeware++.  If not, see <https://www.gnu.org/licenses/>.

import random
import time
from pathlib import Path
from tkinter import Frame, Label, TclError, Toplevel

import utils
from config.settings import Settings
from os_utils import set_borderless
from pack import Pack
from state import State
from PIL import Image, ImageTk


class ForcedViewPopup:
    """Oversized popup that forces the user to admire an image for a set duration.
    No close button, no click-to-close — it just disappears on its own."""

    def __init__(self, root, settings: Settings, pack: Pack, state: State, image_path: Path, comment: str) -> None:
        self.root = root
        self.settings = settings
        self.pack = pack
        self.state = state
        self.media = image_path

        # Pick a random monitor
        self.monitor = utils.random_monitor(self.settings)

        # Randomized size between min and max settings (percentage of screen)
        min_pct = getattr(settings, "ai_forced_view_min_size", 40) / 100
        max_pct = getattr(settings, "ai_forced_view_max_size", 70) / 100
        size_pct = random.uniform(min_pct, max_pct)

        # Target bounds as percentage of screen
        target_w = self.monitor.width * size_pct
        target_h = self.monitor.height * size_pct

        # Open image to get source dimensions
        img = Image.open(str(image_path))
        source_width, source_height = img.size

        # Scale proportionally to fit within target bounds (contain)
        scale_w = target_w / source_width
        scale_h = target_h / source_height
        scale = min(scale_w, scale_h)
        self.width = int(source_width * scale)
        self.height = int(source_height * scale)

        # Center on screen
        self.x = self.monitor.x + (self.monitor.width - self.width) // 2
        self.y = self.monitor.y + (self.monitor.height - self.height) // 2

        # Create window
        self.window = Toplevel(root, bg="black")
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", settings.opacity)
        set_borderless(self.window)

        # Resize image to fit popup while preserving aspect ratio
        img = img.resize((self.width, self.height), Image.LANCZOS)
        photo = ImageTk.PhotoImage(img)

        # Image label — fills entire window
        label = Label(self.window, image=photo, bg="black")
        label.image = photo  # Keep reference
        label.pack(fill="both", expand=True)

        # Comment overlay — semi-transparent black bar at bottom
        comment_frame = Frame(self.window, bg="black")
        comment_frame.place(relx=0.0, rely=1.0, anchor="s", relwidth=1.0, height=40)

        # Make comment frame semi-transparent by lowering its alpha
        comment_label = Label(
            comment_frame, text=comment, wraplength=self.width - 20,
            fg="#ffffff", bg="black",
            font=("Arial", max(12, int(self.width / 40))),
        )
        comment_label.pack(expand=True)

        self.window.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")

        # Track as popup
        state.popup_number += 1
        state.popups.append(self.window)

        # Auto-close after duration
        duration = getattr(settings, "ai_forced_view_duration", 20) * 1000  # ms
        self.window.after(duration, self._fade_and_close)

    def _fade_and_close(self) -> None:
        """Fade out and destroy the popup."""
        try:
            # Fade out by pulsing alpha down
            for _ in range(15):
                self.window.attributes("-alpha", 0.95)
                time.sleep(0.03)
                self.window.attributes("-alpha", 1.0)
                time.sleep(0.03)
        except TclError:
            pass

        # Clean up state
        if self.window in self.state.popups:
            self.state.popups.remove(self.window)
        self.state.popup_number -= 1
        try:
            self.window.destroy()
        except Exception:
            pass
