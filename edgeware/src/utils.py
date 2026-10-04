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

import getpass
import logging
import os
import random
import sys
import time
from hashlib import md5

from config.settings import Settings
from paths import Data, PackPaths
from screeninfo import Monitor, get_monitors


class RedactUsernameFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        return message.replace(getpass.getuser(), "[USERNAME_REDACTED]")


def init_logging(filename: str) -> str:
    Data.LOGS.mkdir(parents=True, exist_ok=True)
    log_time = time.asctime().replace(" ", "_").replace(":", "-")
    log_file = f"{log_time}-{filename}.txt"

    # Windows console defaults to cp1252, which can't encode UTF-8 log chars
    # (→, —, ━, ≥). Reconfigure the console streams to UTF-8 with a fallback so
    # a stray character can never crash a log line. errors="replace" turns any
    # still-unencodable char into "?" instead of raising UnicodeEncodeError.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass  # Non-text stream (e.g. pythonw) or already reconfigured

    # Also set the console code page to UTF-8 on Windows so the glyphs actually
    # render (instead of showing as "?"). Cosmetic — the reconfigure above already
    # stops the crashes.
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        except Exception:
            pass

    handlers = [logging.StreamHandler(stream=sys.stdout), logging.FileHandler(filename=Data.LOGS / log_file, encoding="utf-8")]
    for handler in handlers:
        handler.setFormatter(RedactUsernameFormatter("%(levelname)s:%(message)s"))

    logging.basicConfig(level=logging.INFO, force=True, handlers=handlers)

    logging.info(f"Python version: {sys.version}")
    return log_file


def compute_mood_id(paths: PackPaths) -> str:
    data = []
    for path, dirs, files in os.walk(paths.root):
        data.append(sorted(files))

    return md5(str(sorted(data)).encode()).hexdigest()


def primary_monitor() -> Monitor | None:
    monitors = get_monitors()

    # Return the first monitor if no primary monitor is found
    return next((m for m in monitors if m.is_primary), monitors[0] if monitors else None)


POPUP_FONT_BASELINE = 1440  # min-dim at which base font size applies; bigger screens scale up


def popup_font_size(monitor: Monitor, base_size: int) -> int:
    """Per-monitor caption/close-button font size.

    High-resolution monitors (4K) render popups natively (per-monitor DPI aware),
    so a fixed pt size looks smaller there than on a 1080p screen. Scale with the
    monitor's minimum dimension: <= baseline keeps the base size, above it grows
    proportionally (2160p -> 1.5x). See subliminal_popup for the earlier precedent.
    """
    scale = max(1.0, min(monitor.width, monitor.height) / POPUP_FONT_BASELINE)
    return max(base_size, int(round(base_size * scale)))


def random_monitor(settings: Settings) -> Monitor:
    enabled_monitors = [m for m in get_monitors() if m.name not in settings.disabled_monitors]
    return random.choice(enabled_monitors or primary_monitor())
