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

"""Pocket-TTS engine wrapper — lazy-loaded, thread-safe, ungated weights."""

import logging
import os
from threading import Lock

logger = logging.getLogger(__name__)


class PocketTTSEngine:
    """Thin wrapper around pocket-tts for local TTS with voice cloning."""

    def __init__(self, voice_file: str = ""):
        self._lock = Lock()
        self.model = None
        self.voice_state = None
        self.voice_file = voice_file
        self._loaded = False

    def ensure_loaded(self) -> bool:
        """Lazy-load model + voice on first use. Returns True on success."""
        if self._loaded:
            return True

        with self._lock:
            # Double-check in case another thread loaded it
            if self._loaded:
                return True

            try:
                from pocket_tts import TTSModel

                logger.info("Pocket-TTS: Loading model (first time, downloads weights)...")
                self.model = TTSModel.load_model()

                voice_arg = self.voice_file if self.voice_file else "alba"
                logger.info(f"Pocket-TTS: Loading voice: {voice_arg}")
                self.voice_state = self.model.get_state_for_audio_prompt(voice_arg)

                self._loaded = True
                logger.info("Pocket-TTS: Ready")
                return True
            except Exception as e:
                logger.warning(f"Pocket-TTS load failed: {e}")
                return False

    def synthesize(self, text: str, output_path: str) -> bool:
        """Generate audio from text, write WAV to output_path. Returns True on success."""
        with self._lock:
            if not self.ensure_loaded():
                return False

            try:
                # Replace tildes with periods for natural pauses
                text = text.replace("~", ".")

                audio = self.model.generate_audio(self.voice_state, text)
                scipy_path = output_path.replace(".mp3", ".wav")
                scipy.io.wavfile.write(scipy_path, self.model.sample_rate, audio.numpy())

                # Rename to mp3 for consistency (mpv plays both)
                if scipy_path != output_path and os.path.exists(scipy_path):
                    os.rename(scipy_path, output_path)

                return True
            except Exception as e:
                logger.warning(f"Pocket-TTS synthesis failed: {e}")
                return False


# Module-level singleton — one engine instance per Edgeware++ session
_pocket_engine = None


def get_engine(voice_file: str = "") -> PocketTTSEngine:
    """Get or create the global Pocket-TTS engine."""
    global _pocket_engine
    if _pocket_engine is None or _pocket_engine.voice_file != voice_file:
        _pocket_engine = PocketTTSEngine(voice_file)
    return _pocket_engine
