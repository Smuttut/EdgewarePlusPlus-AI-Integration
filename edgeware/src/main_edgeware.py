# Copyright (C) 2024 Araten & Marigold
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

if __name__ == "__main__":
    import os
    from threading import Thread

    from paths import Data

    # Fix scaling on high resolution displays
    try:
        from ctypes import windll

        windll.shcore.SetProcessDpiAwareness(2)  # Per-monitor DPI aware (prevents bitmap-stretching on high-resolution displays)
    except Exception:
        pass  # Fails on non-Windows systems or if shcore is not available

    # Add mpv to PATH
    os.environ["PATH"] += os.pathsep + str(Data.ROOT)

    def pyglet_run() -> None:
        import pyglet

        pyglet.app.run()

    Thread(target=pyglet_run, daemon=True).start()  # Required for pyglet events

from threading import Thread
from tkinter import Tk
from typing import Any

import utils
from config import first_launch_configure
from config.settings import Settings
from features.audio import play_audio
from features.corruption import corruption_danger_check, handle_corruption
from features.hibernate import main_hibernate, start_main_hibernate
from ai_controller import AIController
from features.image_popup import ImagePopup
from features.misc import (
    handle_discord,
    handle_keyboard,
    handle_mitosis_mode,
    handle_panic_lockout,
    handle_wallpaper,
    make_desktop_icons,
    make_tray_icon,
    open_web,
    send_notification,
)
from features.prompt import Prompt
from features.startup_splash import StartupSplash
from features.subliminal_popup import SubliminalPopup
from features.video_popup import VideoPopup
from os_utils import is_linux
from os_utils.linux_utils import get_desktop_environment
from pack import Pack
from panic import start_panic_listener
from roll import RollTarget, roll_targets
from scripting import run_script
from state import State


def main(root: Tk, settings: Settings, pack: Pack, targets: list[RollTarget], state: State, ai: AIController | None, corruption_bar: Any | None) -> None:
    # Roll fires on timer — AI runs in background and sets dials whenever it responds
    roll_targets(settings, targets)

    # Track last displayed image for vision analysis + popup close tracking
    if ai:
        for popup in state.popups:
            if hasattr(popup, 'media'):
                ai.set_last_displayed_image(popup.media.name)
                break
        # Update corruption bar — read XP from AI controller (the real tracker)
        if corruption_bar:
            corruption_bar._max_level = getattr(ai, "max_corruption_level", None)
            corruption_bar.update(ai.corruption_xp, state.corruption_level)

    # Run AI in background — does NOT block the roll
    if ai:
        ai.run_turn(root)

    delay = settings.ai_turn_delay if ai else settings.delay
    root.after(delay, lambda: main(root, settings, pack, targets, state, ai, corruption_bar))


if __name__ == "__main__":
    utils.init_logging("main")

    first_launch_configure()

    root = Tk()
    root.withdraw()
    settings = Settings()
    pack = Pack(settings.pack_path)
    state = State()

    settings.corruption_mode = settings.corruption_mode and pack.corruption_levels
    corruption_danger_check(settings, pack)

    # AI Controller
    ai = None
    if settings.ai_enabled:
        ai = AIController(settings, pack, state)
        state.ai_controller = ai  # Wire AI reference for behavior tracking
        state.corruption_xp = 0  # XP tracking
        # Speak character's first message if TTS is enabled
        ai.speak_first_message()

    # Corruption Bar (visual feedback)
    corruption_bar = None
    if settings.ai_enabled and getattr(settings, "ai_corruption_bar", True):
        from corruption_bar import CorruptionBar
        corruption_bar = CorruptionBar(root, settings, state)

    # TODO: Use a dict?
    targets = [
        RollTarget(lambda: ImagePopup(root, settings, pack, state), lambda: settings.image_chance if not settings.mitosis_mode else 0),
        RollTarget(lambda: VideoPopup(root, settings, pack, state), lambda: settings.video_chance if not settings.mitosis_mode else 0),
        RollTarget(lambda: SubliminalPopup(settings, pack), lambda: settings.subliminal_chance),
        RollTarget(lambda: Prompt(settings, pack, state), lambda: settings.prompt_chance),
        RollTarget(lambda: play_audio(root, settings, pack, state), lambda: settings.audio_chance),
        RollTarget(lambda: open_web(pack), lambda: settings.web_chance),
        RollTarget(lambda: send_notification(settings, pack), lambda: settings.notification_chance),
    ]

    # For some reason, when two windows are spawned very quickly, some WMs will place the most
    # recent one /below/ the other rather than on top. This can cause subliminals to be occluded.
    if is_linux() and get_desktop_environment() in ("i3", "dwm", "bspwm", "xmonad", "openbox"):
        targets = targets[::-1]

    def start_main() -> None:
        make_tray_icon(root, settings, pack, state, lambda: main_hibernate(root, settings, pack, state, targets))
        make_desktop_icons(settings)
        handle_keyboard(root, settings, state)
        start_panic_listener(root, settings, state)
        handle_corruption(root, settings, pack, state)
        handle_discord(settings, pack)
        handle_panic_lockout(root, settings, state)
        handle_mitosis_mode(root, settings, pack, state)
        run_script(root, settings, pack, state)

        if settings.hibernate_mode:
            start_main_hibernate(root, settings, pack, state, targets)
        else:
            handle_wallpaper(root, settings, pack, state)
            main(root, settings, pack, targets, state, ai, corruption_bar)

    if settings.startup_splash:
        StartupSplash(settings, pack, start_main)
    else:
        start_main()

    root.mainloop()
