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

from tkinter import Tk

from config.settings import Settings
from pack import Pack
from state import State


def filter_avoid_list(settings: Settings, dirs: list[str]) -> None:
    for dir in dirs.copy():
        if dir in settings.drive_avoid_list or dir[0] == ".":
            dirs.remove(dir)


def fill_drive(root: Tk, settings: Settings, pack: Pack, state: State) -> None:
    # Permanently disabled in this mod (AI-Integration): config/vars.py and
    # config/settings.py force the setting off, so a pack preset or imported
    # config can never enable it. This no-op is the final line of defence.
    return


def replace_images(settings: Settings, pack: Pack) -> None:
    # Permanently disabled in this mod (AI-Integration) — see fill_drive().
    return
