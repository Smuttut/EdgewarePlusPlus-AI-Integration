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

"""Shared audio playback for TTS.

The TTS paths (edge-tts / pocket-tts) synthesize an MP3 and need to play it.
Historically every call site shelled out to a standalone ``mpv`` executable,
which broke on any machine that hadn't separately installed mpv on PATH
(``[WinError 2] The system cannot find the file specified``).

The setup script already bundles ``libmpv-2.dll`` into ``data/`` for the
embedded video player, so we play audio through the Python ``mpv`` binding
first (reusing that bundled library — no extra install needed) and only fall
back to a system ``mpv`` executable if the binding is unavailable.
"""

import logging
import os
import subprocess
import sys


def _ensure_bundled_dll_path() -> None:
    """Make sure the bundled ``libmpv-2.dll`` in ``data/`` is discoverable.

    On Windows the DLL search path does not automatically include ``data/``
    for the ctypes-based ``mpv`` binding, so we add it explicitly. Safe to call
    repeatedly (add_dll_directory is idempotent per path).
    """
    if not sys.platform.startswith("win"):
        return
    try:
        from paths import Data

        data_root = str(Data.ROOT)
        if os.path.isdir(data_root):
            os.add_dll_directory(data_root)
    except Exception:
        # paths not importable in this context — the app's startup already
        # appended data/ to PATH, so the binding may still find it.
        pass


def play_audio_file(path: str, timeout: int = 600, volume: int = 100) -> bool:
    """Play an audio file and block until it finishes.

    Tries the bundled libmpv (Python ``mpv`` binding) first, then a system
    ``mpv`` executable. Returns ``True`` if the file was played, ``False`` if
    no playback path succeeded.

    ``timeout`` bounds how long we wait for the file to finish. A timeout is
    treated as played (the audio already reached the user) rather than retried
    through the other backend — a retry would restart the audio from zero.

    ``volume`` is the playback level in percent (0-200; above 100 is
    amplification, which mpv supports without clipping).
    """
    _ensure_bundled_dll_path()

    # 1. Bundled libmpv via the Python binding (no extra install required).
    #    vo="null" keeps audio-only (no video window flashes on Windows).
    try:
        import mpv

        player = mpv.MPV(vo="null", terminal=False, osc=False, volume=volume)
        try:
            player.play(str(path))
            try:
                player.wait_for_playback(timeout=timeout)
            except TimeoutError:
                # The file was still playing when the cutoff hit. Treat it
                # as played: falling through to the system-mpv fallback
                # would replay the same audio from the start.
                logging.warning("Audio playback timed out; treating as played")
        finally:
            try:
                player.terminate()
            except Exception:
                pass
        logging.info("Audio played via bundled libmpv")
        return True
    except Exception as e:
        logging.info(f"Bundled libmpv playback unavailable ({e}); trying system mpv")

    # 2. System mpv executable fallback (covers Linux/macOS and manual installs).
    try:
        proc = subprocess.Popen(
            ["mpv", "--no-terminal", "--no-osc", "--no-video", f"--volume={volume}", str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            proc.wait(timeout=timeout)
        except TimeoutError:
            # Popen.wait does not kill the child on timeout. Kill it, or it
            # orphans and keeps playing under the next TTS lines.
            proc.kill()
            proc.wait()
            logging.warning("System mpv playback timed out; player killed, treating as played")
            return True
        logging.info("Audio played via system mpv")
        return True
    except Exception as e:
        logging.warning(f"System mpv playback failed: {e}")
        return False


def describe_playback_failure() -> str:
    """Human-friendly message for when no audio playback path was available."""
    return (
        "No audio player found.\n\n"
        "The bundled libmpv (from EdgewareSetup.bat) should handle this — "
        "re-run the setup script, or install mpv and add it to your PATH."
    )
