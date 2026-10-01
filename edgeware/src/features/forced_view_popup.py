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
from roll import roll
from state import State
from PIL import Image, ImageFilter, ImageTk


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

        # Resize image to fit popup while preserving aspect ratio.
        # Normalize mode BEFORE ImageTk.PhotoImage — raw P/LA/CMYK modes from
        # exotic files don't paint reliably (regular popups do .convert("RGBA")).
        img = img.convert("RGB").resize((self.width, self.height), Image.LANCZOS)

        # Denial level: blur the image so the content can't be seen properly
        # (same filter set as regular popups; settings.denial_chance is 100 on denial levels).
        self.denial = roll(self.settings.denial_chance)
        if self.denial:
            filters = [ImageFilter.GaussianBlur(5), ImageFilter.GaussianBlur(10), ImageFilter.GaussianBlur(20), "resizeblur"]
            weights = [1, 1, 1, 3]  # resizeblur = same probability as choosing a gaussian blur
            chosen = random.choices(filters, weights=weights)[0]
            if chosen == "resizeblur":
                shrink_d = random.randint(5, 15)
                img = img.resize((int(self.width / shrink_d), int(self.height / shrink_d)), Image.BILINEAR)
                img = img.resize((self.width, self.height), Image.NEAREST)
            else:
                img = img.filter(chosen)

        # Hypno level: hypnotic spiral overlaid on the content (same compositing as regular popups).
        self.hypno = roll(self.settings.hypno_chance)
        if self.hypno:
            from features.video_player import VideoPlayer
            img = img.convert("RGBA")
            img.putalpha(int((1 - self.settings.hypno_opacity) * 255))
            self.player = VideoPlayer(self.window, self.settings, self.width, self.height)
            self.player.properties["video-scale-x"] = max(self.width / self.height, 1)
            self.player.properties["video-scale-y"] = max(self.height / self.width, 1)
            self.player.play(self.pack.random_hypno(), img)
        else:
            photo = ImageTk.PhotoImage(img)

            # Image label — fills entire window
            label = Label(self.window, image=photo, bg="black")
            label.image = photo  # Keep reference
            label.pack(fill="both", expand=True)

        # Comment overlay removed — TTS speaks the analysis instead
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

        # Clean up the hypno video player (if it was used)
        if getattr(self, "player", None) is not None:
            try:
                self.player.close()
            except Exception:
                pass

        # Clean up state
        if self.window in self.state.popups:
            self.state.popups.remove(self.window)
        self.state.popup_number -= 1
        try:
            self.window.destroy()
        except Exception:
            pass
