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

import logging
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

    def __init__(self, root, settings: Settings, pack: Pack, state: State, image_path: Path, comment: str, on_close=None) -> None:
        self.root = root
        self.settings = settings
        self.pack = pack
        self.state = state
        self.media = image_path
        self.on_close = on_close  # controller callback: fired when the popup fades + closes

        # Pick a random monitor
        self.monitor = utils.random_monitor(self.settings)

        # Randomized size between min and max settings (percentage of screen)
        min_pct = getattr(settings, "ai_forced_view_min_size", 40) / 100
        max_pct = getattr(settings, "ai_forced_view_max_size", 70) / 100
        size_pct = random.uniform(min_pct, max_pct)

        # Target bounds as percentage of screen
        target_w = self.monitor.width * size_pct
        target_h = self.monitor.height * size_pct

        # Optional theme-colored border (0 = off). The wrapper Frame's padding IS
        # the border; image content is sized to the inset area so nothing clips.
        # theme.fg is the active theme accent — follows the AI's level-up theme
        # changes automatically (read from the live settings.theme at build time).
        self.border = int(getattr(settings, "ai_forced_view_border", 6) or 0)
        theme = getattr(settings, "theme", None)
        self.border_color = theme.fg if theme is not None else "white"

        # Open image to get source dimensions
        img = Image.open(str(image_path))
        source_width, source_height = img.size

        # Scale proportionally to fit within the border-inset content box (contain).
        # Window = content + 2*border, so the image fills its box exactly (no
        # aspect-ratio skew) and the border never clips the picture.
        disp_w = target_w - 2 * self.border
        disp_h = target_h - 2 * self.border
        scale_w = disp_w / source_width
        scale_h = disp_h / source_height
        scale = min(scale_w, scale_h)
        self.disp_w = int(source_width * scale)
        self.disp_h = int(source_height * scale)
        self.width = self.disp_w + 2 * self.border
        self.height = self.disp_h + 2 * self.border

        # Center on screen
        self.x = self.monitor.x + (self.monitor.width - self.width) // 2
        self.y = self.monitor.y + (self.monitor.height - self.height) // 2

        # Create window (bg matches the border so no black flash at the edges)
        self.window = Toplevel(root, bg=self.border_color if self.border else "black")
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", settings.opacity)
        set_borderless(self.window)

        # Border = wrapper Frame whose padding is the visible border. The image
        # label (or hypno VideoPlayer) parents into it; 0 keeps the flat layout.
        if self.border:
            container = Frame(self.window, bg=self.border_color, padx=self.border, pady=self.border)
            container.pack(fill="both", expand=True)
        else:
            container = self.window

        # Give the window its FINAL geometry before any mpv-backed widget is
        # created or played. An overrideredirect Toplevel starts at a default
        # position; if the hypno branch below spawns the mpv child while the
        # window is still unpositioned/mid-move, mpv can attach to a transient
        # HWND state and never paint (black box). Regular popups set geometry
        # before play — mirror that proven ordering.
        self.window.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")

        # Resize image to fit popup while preserving aspect ratio.
        # Normalize mode BEFORE ImageTk.PhotoImage — raw P/LA/CMYK modes from
        # exotic files don't paint reliably (regular popups do .convert("RGBA")).
        img = img.convert("RGB").resize((self.disp_w, self.disp_h), Image.LANCZOS)

        # Denial level: blur the image so the content can't be seen properly
        # (same filter set as regular popups; settings.denial_chance is 100 on denial levels).
        self.denial = roll(self.settings.denial_chance)
        if self.denial:
            filters = [ImageFilter.GaussianBlur(5), ImageFilter.GaussianBlur(10), ImageFilter.GaussianBlur(20), "resizeblur"]
            weights = [1, 1, 1, 3]  # resizeblur = same probability as choosing a gaussian blur
            chosen = random.choices(filters, weights=weights)[0]
            if chosen == "resizeblur":
                shrink_d = random.randint(5, 15)
                img = img.resize((int(self.disp_w / shrink_d), int(self.disp_h / shrink_d)), Image.BILINEAR)
                img = img.resize((self.disp_w, self.disp_h), Image.NEAREST)
            else:
                img = img.filter(chosen)

        # Hypno level: hypnotic spiral overlaid on the content (same compositing as regular popups).
        self.hypno = roll(self.settings.hypno_chance)
        if self.hypno:
            from features.video_player import VideoPlayer
            img = img.convert("RGBA")
            img.putalpha(int((1 - self.settings.hypno_opacity) * 255))
            self.player = VideoPlayer(container, self.settings, self.disp_w, self.disp_h)
            self.player.properties["video-scale-x"] = max(self.width / self.height, 1)
            self.player.properties["video-scale-y"] = max(self.height / self.width, 1)
            self.player.play(self.pack.random_hypno(), img)
            # Resilience: in subprocess mode the mpv child is a fresh
            # interpreter (~1s boot). If its window attach fails, the child
            # dies and this widget stays a black box for the whole duration.
            # Watch it, and fall back to the plain image (we still hold the
            # composited `img`) so the popup never shows black.
            self.window.after(4000, lambda: self._mpv_fallback(img))
        else:
            photo = ImageTk.PhotoImage(img)

            # Image label — fills entire window
            label = Label(container, image=photo, bg="black")
            label.image = photo  # Keep reference
            label.pack(fill="both", expand=True)

        # Comment overlay removed — TTS speaks the analysis instead

        # Track as popup
        state.popup_number += 1
        state.popups.append(self.window)

        # Auto-close after duration
        duration = getattr(settings, "ai_forced_view_duration", 20) * 1000  # ms
        self.window.after(duration, self._fade_and_close)

    def _mpv_fallback(self, img) -> None:
        """Hypno safety net (Tk thread, ~4s after spawn): if the mpv child
        process died (usually the window-attach race), swap the black
        VideoPlayer for a plain image label. img is the composited image
        from build time (denial blur already applied)."""
        try:
            if not self.window.winfo_exists():
                return  # popup already closed
            player = getattr(self, "player", None)
            if player is None:
                return
            proc = getattr(player, "process", None)
            if proc is None or proc.is_alive():
                return  # embedded mode (no subprocess) or mpv is healthy
            logging.warning(
                f"AI forced view: mpv child died (exitcode={proc.exitcode}); falling back to plain image"
            )
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                player.destroy()
            except Exception:
                pass
            photo = ImageTk.PhotoImage(img.convert("RGB"))
            label = Label(player.master, image=photo, bg="black")
            label.image = photo  # Keep reference
            label.pack(fill="both", expand=True)
        except Exception as e:
            logging.warning(f"AI forced view: mpv fallback failed: {e}")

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
        # Controller hook (spam hold window ends, etc.). try/except'd: a
        # callback failure must never leave the popup unclosed.
        if self.on_close is not None:
            try:
                self.on_close()
            except Exception:
                pass
