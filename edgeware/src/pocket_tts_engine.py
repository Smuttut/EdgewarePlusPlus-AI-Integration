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

"""Pocket-TTS engine wrapper — lazy-loaded, thread-safe, local voice storage."""

import logging
import math
import os
import shutil
import tempfile
import time
from pathlib import Path
from threading import RLock, Thread

from paths import Data

logger = logging.getLogger(__name__)

# Predefined voices shipped with pocket-tts (lunahr/pocket-tts-ungated,
# languages/english/embeddings/ — these match the model in the same repo)
BUILTIN_VOICES = [
    "alba", "anna", "azelma", "bill_boerst", "caro_davy", "charles",
    "cosette", "eponine", "estelle", "eve", "fantine", "george",
    "giovanni", "jane", "javert", "jean", "juergen", "lola", "marius",
    "mary", "michael", "paul", "peter_yearsley", "rafael", "stuart_bell",
    "vera",
]

# Voice directories under edgeware/data/voices/
POCKET_VOICES_DIR = Data.ROOT / "voices" / "pocket-tts"
# Shared user clone samples — relocated out of the pocket-tts model dir so
# every TTS engine (Pocket-TTS here, audio.cpp via voice_ref) reads one
# folder. Old location: voices/pocket-tts/clones (one-shot migration below).
POCKET_CLONES_DIR = Data.CLONES_DIR
# Normalized clone audio cache (16-bit mono 24 kHz — pocket-tts native format)
POCKET_CLONE_CACHE_DIR = POCKET_CLONES_DIR / ".cache"

# Local model storage — mirrors the voice pattern so the model lives in our
# data folder and the HF cache (which is per-user, per-machine, and easily
# interrupted) is only a staging area.
POCKET_MODEL_DIR = Data.ROOT / "pocket-tts"
POCKET_MODEL_PATH = POCKET_MODEL_DIR / "model.safetensors"
# Sentencepiece tokenizer — kept local too, so loading never phones home to
# HF (an unpinned hf:// path triggers a network ETag check on every load).
POCKET_TOKENIZER_PATH = POCKET_MODEL_DIR / "tokenizer.model"

# Ungated repo constants.
# NOTE: the top-level tts_b6369a24.safetensors + embeddings_v3/ are a NEWER
# model generation that pocket-tts 2.1.0 cannot load (strict load fails).
# The languages/english/ tree is the full voice-cloning model that matches
# the installed library — use that.
_REPO_ID = "lunahr/pocket-tts-ungated"
_MODEL_FILE = "languages/english/model.safetensors"
_TOKENIZER_FILE = "languages/english/tokenizer.model"
_VOICE_DIR = "languages/english/embeddings"


class DownloadProgress:
    """Holds live download state that the UI can poll."""

    def __init__(self):
        self.percent = 0
        self.speed_mbps = 0.0
        self.done = False
        self.error: str | None = None

    @property
    def status_text(self) -> str:
        if self.error:
            return f"Error: {self.error}"
        if self.done:
            return "Downloaded ✓"
        if self.percent > 0:
            return f"Downloading… {self.percent}% ({self.speed_mbps:.1f} MB/s)"
        return "Not downloaded"


class PocketTTSEngine:
    """Thin wrapper around pocket-tts for local TTS with voice cloning."""

    def __init__(
        self,
        builtin_voice: str = "alba",
        clone_voice: str = "",
        voice_file: str = "",
        voice_source: str = "builtin",
        cleanup_symbols: str = "~",
    ):
        self._lock = RLock()
        self.model = None
        self.voice_state = None
        self.builtin_voice = builtin_voice
        self.clone_voice = clone_voice
        self.voice_file = voice_file
        self.voice_source = voice_source  # "builtin" or "clone"
        # Comma-separated symbols to replace with a pause before synthesis
        # (mirrors aiTtsCleanupSymbols; "" = no cleanup, "~" = legacy default).
        self.cleanup_symbols = cleanup_symbols
        self._loaded = False
        self._active_voice_arg: str | None = None  # exact arg used for the current voice_state
        self._download_progress = DownloadProgress()

    # ---- Model status ----

    @staticmethod
    def is_model_downloaded() -> bool:
        """Check if the model weights exist locally (data folder or HF cache)."""
        return PocketTTSEngine.model_status() == "ok"

    @staticmethod
    def model_status() -> str:
        """Three-state model availability for the UI.

        Returns:
          "ok"        — the actual model file is present (data folder or HF cache).
          "incomplete"— a prior download left the repo folder but no model file
                        (the exact Windows failure: checkmark showed, load failed).
                        UI should prompt a re-download.
          "missing"   — nothing at all.
        """
        if PocketTTSEngine.local_model_path() is not None:
            return "ok"
        # Repo folder exists but the model file isn't in it → incomplete download.
        hf_home = os.environ.get("HF_HOME", os.path.expanduser("~/.cache/huggingface"))
        model_dir = Path(hf_home) / "hub" / "models--lunahr--pocket-tts-ungated"
        if model_dir.exists():
            return "incomplete"
        return "missing"

    @staticmethod
    def is_voice_downloaded(voice_name: str) -> bool:
        """Check if a specific voice's weights are in our local data folder."""
        voice_file = POCKET_VOICES_DIR / f"{voice_name}.safetensors"
        return voice_file.exists()

    @staticmethod
    def local_voice_path(voice_name: str) -> str | None:
        """Return the local path for a voice if it exists, else None."""
        voice_file = POCKET_VOICES_DIR / f"{voice_name}.safetensors"
        return str(voice_file) if voice_file.exists() else None

    @staticmethod
    def normalize_clone_audio(src_path: str) -> str:
        """
        Normalize a clone audio file to pocket-tts's native format:
        16-bit mono 24 kHz WAV.

        Why: pocket-tts's .wav reader hardcodes a 16-bit PCM interpretation
        (np.frombuffer(raw, dtype=np.int16)), so 24/32-bit WAVs get decoded
        as garbage — pitch-shifted static with the real voice buried in it.
        We re-encode to a clean 16-bit mono 24 kHz file and hand pocket-tts
        that instead.

        Cached in clones/.cache/ keyed by filename + mtime + size, so the
        conversion only happens once per source file.
        """
        import scipy.io
        import numpy as np

        src = Path(src_path)
        if not src.exists():
            raise FileNotFoundError(f"Clone audio not found: {src}")

        POCKET_CLONE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_path = POCKET_CLONE_CACHE_DIR / f"{src.stem}_24k_mono.wav"

        # Cache hit? (same name, size, and mtime as a previous run)
        stat = src.stat()
        cache_key = f"{src.name}|{stat.st_size}|{int(stat.st_mtime)}"
        key_file = POCKET_CLONE_CACHE_DIR / f"{src.stem}.key"
        if cache_path.exists() and key_file.exists():
            try:
                if key_file.read_text(encoding="utf-8").strip() == cache_key:
                    logger.info(f"Pocket-TTS: Using cached normalized clone audio: {cache_path.name}")
                    return str(cache_path)
            except OSError:
                pass

        rate, data = scipy.io.wavfile.read(str(src))
        original_info = f"{data.dtype} {rate} Hz"
        if data.ndim == 2:
            original_info += f" {data.shape[1]}ch"

        # Decode to float32 in [-1, 1]
        if data.dtype == np.int16:
            samples = data.astype(np.float32) / 32768.0
        elif data.dtype == np.int32:
            # scipy left-shifts 24-bit samples into int32 (peak ~2^31)
            samples = data.astype(np.float32) / 2147483648.0
        elif data.dtype == np.uint8:
            samples = (data.astype(np.float32) - 128.0) / 128.0
        elif np.issubdtype(data.dtype, np.floating):
            samples = data.astype(np.float32)
        else:
            samples = data.astype(np.float32)

        # Downmix to mono
        if samples.ndim == 2:
            samples = samples.mean(axis=1)

        # Resample to 24 kHz (pocket-tts native rate)
        target_rate = 24000
        if rate != target_rate:
            import scipy.signal

            samples = scipy.signal.resample_poly(samples, target_rate, rate)

        # Clamp and convert to int16
        samples = np.clip(samples, -1.0, 1.0)
        pcm16 = (samples * 32767.0).astype(np.int16)

        scipy.io.wavfile.write(str(cache_path), target_rate, pcm16)
        key_file.write_text(cache_key, encoding="utf-8")

        duration = len(pcm16) / target_rate
        logger.info(
            f"Pocket-TTS: Clone audio normalized: {src.name} "
            f"({original_info}) -> 16-bit mono 24 kHz, {duration:.1f}s "
            f"({cache_path.name})"
        )
        return str(cache_path)

    @staticmethod
    def local_model_path() -> str | None:
        """Return the local path to the model weights.

        Checks our data folder first (edgeware/data/pocket-tts/model.safetensors),
        then the HF cache. Returns None if the model isn't available locally.
        """
        if POCKET_MODEL_PATH.exists():
            return str(POCKET_MODEL_PATH)
        try:
            from huggingface_hub import try_to_load_from_cache

            cached = try_to_load_from_cache(
                repo_id=_REPO_ID, repo_type="model", filename=_MODEL_FILE
            )
            if cached is not None:
                return str(cached)
        except Exception:
            pass
        return None

    @staticmethod
    def ensure_local_tokenizer() -> str | None:
        """Return the local path to the sentencepiece tokenizer.

        Downloads it from the ungated repo into our data folder on first use
        (it's tiny — a few MB) so that model loading never needs to phone
        home to HF. A plain local path in the config makes pocket-tts's
        download_if_necessary() return it as-is with zero network.
        """
        if POCKET_TOKENIZER_PATH.exists():
            return str(POCKET_TOKENIZER_PATH)
        try:
            PocketTTSEngine._download_to_local(_TOKENIZER_FILE, POCKET_TOKENIZER_PATH)
            return str(POCKET_TOKENIZER_PATH)
        except Exception as e:
            logger.warning(f"Pocket-TTS: Local tokenizer download failed: {e}", exc_info=True)
            return None

    @staticmethod
    def _build_local_config(model_path: str) -> str:
        """
        Build a temp config YAML that points weights_path at our local model
        file. This stops pocket-tts from trying the gated kyutai/pocket-tts
        repo (which needs an HF token) and silently falling back to the
        voice-cloning-less variant.
        """
        import yaml

        # Start from the library's stock english config so every other field
        # (mimi, flow_lm, tokenizer) stays correct, then override the model
        # weights path to our locally-downloaded file.
        try:
            import pocket_tts

            pkg_file = getattr(pocket_tts, "__file__", None)
            stock = Path(pkg_file).parent / "config" / "english.yaml" if pkg_file else None
            if stock and stock.exists():
                with open(stock, "r", encoding="utf-8") as f:
                    cfg = yaml.safe_load(f)
            else:
                cfg = {}
        except Exception:
            cfg = {}

        cfg["weights_path"] = model_path
        # Point the tokenizer at our local copy too — an unpinned hf:// path
        # makes pocket-tts do a network ETag check on every load.
        cfg.setdefault("flow_lm", {})
        cfg["flow_lm"].setdefault("lookup_table", {})
        local_tokenizer = PocketTTSEngine.ensure_local_tokenizer()
        lt = cfg["flow_lm"]["lookup_table"]
        lt["tokenizer_path"] = (
            local_tokenizer
            or f"hf://{_REPO_ID}/{_TOKENIZER_FILE}"
        )
        # 3.2.0's stock config defaults the tokenizer kind to "tokenizers"
        # (expects a tokenizer.json), but the mirror only ships the
        # sentencepiece .model binary — reading it as JSON fails with
        # "stream did not contain valid UTF-8". A .model file must always be
        # read with the sentencepiece backend (no-op on 2.1.0, where the
        # field already says "sentencepiece").
        if str(lt["tokenizer_path"]).split("@")[0].endswith(".model"):
            lt["tokenizer"] = "sentencepiece"

        fd, tmp = tempfile.mkstemp(prefix="pocket_cfg_", suffix=".yaml")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg, f)
        return tmp

    # ---- Download with progress ----

    @staticmethod
    def _make_progress_tqdm(progress: DownloadProgress, stall_timeout: float = 180.0):
        """Build a tqdm subclass that mirrors download progress into `progress`
        and flips it to an error if no data arrives for `stall_timeout` seconds.

        huggingface_hub instantiates this class for the streaming transfer and
        calls update(n) per received chunk (n = bytes), so it doubles as our
        stall watchdog — the exact failure mode that left the Windows download
        stuck at 'yellow' forever under huggingface_hub 0.36.
        """
        import time

        from tqdm.auto import tqdm

        # NOTE: tqdm(disable=True) does NOT increment self.n (update() is a
        # no-op for the counter), so we track received bytes ourselves.
        state = {"last": time.monotonic(), "total": 0, "stalled": False, "received": 0}

        class _ProgressTqdm(tqdm):
            def __init__(self, *args, **kwargs):
                kwargs["disable"] = True
                super().__init__(*args, **kwargs)
                state["total"] = int(self.total or 0)
                state["last"] = time.monotonic()

            def update(self, n=1):
                now = time.monotonic()
                gap = now - state["last"]
                state["last"] = now
                state["received"] += n
                super().update(n)
                if state["total"] > 0:
                    progress.percent = max(progress.percent, min(99, int(state["received"] * 100 / state["total"])))
                    if gap > 0:
                        progress.speed_mbps = round((n / 1024 / 1024) / gap, 2)
                if not state["stalled"] and gap > stall_timeout:
                    state["stalled"] = True
                    progress.error = f"Download stalled (no data for {int(stall_timeout)}s)"
                    logger.warning(f"Pocket-TTS: {progress.error}")

            def close(self):
                try:
                    super().close()
                except Exception:
                    pass

        return _ProgressTqdm

    @staticmethod
    def _clean_local_dir_artifacts(workdir: Path, filename: str) -> None:
        """Remove the subpath tree + .cache metadata that local_dir leaves behind.

        hf_hub_download(local_dir=...) writes to workdir/<subpath>/<name> and a
        workdir/.cache/ metadata folder. After we move the file to its flat
        destination, both are dead weight — clean them so the data folder stays
        tidy and re-runs don't get confused by stale partial trees.
        """
        top = filename.split("/", 1)[0] if "/" in filename else None
        if top:
            sub_dir = workdir / top
            if sub_dir.exists():
                shutil.rmtree(sub_dir, ignore_errors=True)
        cache_dir = workdir / ".cache"
        if cache_dir.exists():
            shutil.rmtree(cache_dir, ignore_errors=True)

    @staticmethod
    def _download_to_local(filename: str, dest: Path, progress: DownloadProgress | None = None,
                           stall_timeout: float = 180.0) -> Path:
        """Download a repo file directly into `dest` (flat), skipping the HF cache.

        Uses local_dir so the bytes land straight in our data folder (no 2× disk
        usage, no big writes into C:\\Users\\<you>\\.cache that Windows Defender
        likes to stall). The file is written to <dest.parent>/<subpath>/<name>,
        then moved to the flat `dest`.
        """
        from huggingface_hub import hf_hub_download

        dest.parent.mkdir(parents=True, exist_ok=True)
        workdir = dest.parent
        tqdm_class = PocketTTSEngine._make_progress_tqdm(progress, stall_timeout) if progress else None

        logger.info(f"Pocket-TTS: Downloading {filename} to {dest}…")
        hf_path = hf_hub_download(
            repo_id=_REPO_ID,
            repo_type="model",
            filename=filename,
            local_dir=str(workdir),
            tqdm_class=tqdm_class,
        )
        hf_path = Path(hf_path)
        if hf_path != dest:
            if dest.exists():
                dest.unlink()
            shutil.move(str(hf_path), str(dest))
        PocketTTSEngine._clean_local_dir_artifacts(workdir, filename)
        logger.info(f"Pocket-TTS: Stored {dest.name} at {dest}")
        return dest

    def download_model(self, progress_callback=None) -> None:
        """
        Download model weights + tokenizer from the ungated repo in a background
        thread, straight into our data folder. progress_callback(percent, speed)
        is called on completion.

        Idempotent: if a download is already in flight (another entry point
        started it), this returns the existing progress instead of resetting it
        — so the Download button, Test Voice, and the session-start path can all
        safely call this and share one download.
        """
        global _IN_PROGRESS_DOWNLOAD
        if _IN_PROGRESS_DOWNLOAD is not None:
            prog = _IN_PROGRESS_DOWNLOAD
            if not prog.done and not prog.error:
                logger.info("Pocket-TTS: Model download already in progress — reusing it")
                self._download_progress = prog
                return
        self._download_progress = DownloadProgress()
        progress = self._download_progress

        def _do_download():
            global _IN_PROGRESS_DOWNLOAD
            _IN_PROGRESS_DOWNLOAD = progress
            try:
                start = time.time()
                POCKET_MODEL_DIR.mkdir(parents=True, exist_ok=True)

                # Model (the big one, ~209 MB) — drives the progress bar + watchdog.
                if POCKET_MODEL_PATH.exists():
                    logger.info("Pocket-TTS: Model already present, skipping download")
                    progress.percent = 100
                else:
                    self._download_to_local(_MODEL_FILE, POCKET_MODEL_PATH, progress)

                # Tokenizer (a few MB) — no progress tracking (tiny + fast); the
                # model's watchdog is what matters. Non-fatal if it fails.
                if not POCKET_TOKENIZER_PATH.exists():
                    try:
                        self._download_to_local(_TOKENIZER_FILE, POCKET_TOKENIZER_PATH)
                    except Exception as e:
                        logger.warning(f"Pocket-TTS: Tokenizer download failed: {e}")

                elapsed = time.time() - start
                progress.percent = 100
                progress.done = True

                if progress_callback:
                    progress_callback(100, progress.speed_mbps)

                logger.info(f"Pocket-TTS: Model + tokenizer ready at {POCKET_MODEL_DIR} ({elapsed:.1f}s)")
            except Exception as e:
                progress.error = str(e)
                logger.warning(f"Pocket-TTS download failed: {e}", exc_info=True)
            finally:
                if _IN_PROGRESS_DOWNLOAD is progress:
                    _IN_PROGRESS_DOWNLOAD = None

        thread = Thread(target=_do_download, daemon=True)
        thread.start()

    def _auto_download_model(self) -> str | None:
        """Auto-download the model if missing and return its local path, or None.

        Mirrors the voice auto-download: starts download_model() against the
        ungated repo and waits for it to finish (up to 20 minutes; the built-in
        stall watchdog caps real network hangs at 180 s of no data). Called
        from ensure_loaded() so Test Voice / session start never dead-end on a
        missing model.
        """
        logger.info("Pocket-TTS: Model missing — auto-downloading (~209 MB) from the ungated repo…")
        self.download_model()
        prog = self._download_progress
        for _ in range(2400):  # max 20 min
            if prog.done or prog.error:
                break
            time.sleep(0.5)
        if prog.error:
            logger.warning(f"Pocket-TTS: Model auto-download failed: {prog.error}")
            return None
        path = self.local_model_path()
        if path:
            logger.info(f"Pocket-TTS: Model auto-downloaded to {path}")
        return path

    def download_voice(self, voice_name: str, progress_callback=None) -> DownloadProgress:
        """
        Download a specific voice's weights from the ungated repo straight into
        our local data folder (no HF cache, no 2× disk usage).
        """
        progress = DownloadProgress()

        def _do_voice_download():
            try:
                start = time.time()
                local_path = POCKET_VOICES_DIR / f"{voice_name}.safetensors"
                self._download_to_local(
                    f"{_VOICE_DIR}/{voice_name}.safetensors",
                    local_path,
                    progress,
                    stall_timeout=120.0,
                )

                elapsed = time.time() - start
                progress.percent = 100
                progress.done = True

                if progress_callback:
                    progress_callback(100, progress.speed_mbps)

                logger.info(f"Pocket-TTS: Voice '{voice_name}' downloaded to {local_path} in {elapsed:.1f}s")
            except Exception as e:
                progress.error = str(e)
                logger.warning(f"Pocket-TTS voice download failed for '{voice_name}': {e}", exc_info=True)

        thread = Thread(target=_do_voice_download, daemon=True)
        thread.start()

        return progress

    @property
    def download_progress(self) -> DownloadProgress:
        return self._download_progress

    # ---- Voice discovery ----

    @staticmethod
    def list_clone_voices() -> list[str]:
        """Scan clones directory for audio files user placed there.

        Returns basenames (e.g. "myclone.wav") so the UI dropdown stays
        readable. Use clone_voice_path() to resolve back to a full path.
        """
        PocketTTSEngine._migrate_clone_dir()
        POCKET_CLONES_DIR.mkdir(parents=True, exist_ok=True)
        voices = []
        for ext in ("*.wav", "*.mp3", "*.ogg", "*.flac"):
            voices.extend(p.name for p in POCKET_CLONES_DIR.glob(ext))
        return sorted(voices)

    @staticmethod
    def _migrate_clone_dir() -> None:
        """One-shot, idempotent move of clone samples from the old
        pocket-tts-specific folder into the shared edgeware/data/voices/clones.

        Existing users who dropped .wav files under voices/pocket-tts/clones
        before the relocation keep working: their samples (including the
        .cache/ normalization cache) move over on the next scan. Files never
        overwrite — a collision is renamed <stem>-old<ext>. Runs at every
        list_clone_voices() call (tab build + Refresh) but is a no-op once
        the old dir is gone.
        """
        old_dir = POCKET_VOICES_DIR / "clones"
        if not old_dir.is_dir():
            return
        try:
            POCKET_CLONES_DIR.mkdir(parents=True, exist_ok=True)
            for entry in sorted(old_dir.iterdir()):
                target = POCKET_CLONES_DIR / entry.name
                if target.exists():
                    target = POCKET_CLONES_DIR / f"{entry.stem}-old{entry.suffix}"
                shutil.move(str(entry), str(target))
            old_dir.rmdir()
            logger.info(f"Pocket-TTS: clone samples migrated from {old_dir} to {POCKET_CLONES_DIR}")
        except Exception as e:
            # Migration is best-effort — never break the dropdown over it.
            logger.warning(f"Pocket-TTS: clone dir migration failed — {e}")

    @staticmethod
    def clone_voice_path(name: str) -> str | None:
        """Resolve a clone voice name (or legacy full path) to a real file.

        Accepts both basenames ("myclone.wav") and full paths (legacy config
        values) and returns the absolute path if the file exists, else None.
        """
        if not name:
            return None
        candidate = Path(name)
        if candidate.is_absolute():
            if candidate.is_file():
                return str(candidate)
            # Legacy full path that no longer exists — try basename
            candidate = POCKET_CLONES_DIR / candidate.name
        else:
            candidate = POCKET_CLONES_DIR / name
        return str(candidate) if candidate.is_file() else None

    @staticmethod
    def builtin_voice_names() -> list[str]:
        return list(BUILTIN_VOICES)

    # ---- Voice resolution ----

    def _ensure_builtin_voice_file(self, voice_name: str) -> str | None:
        """Return the local .safetensors path for a builtin voice.

        Auto-downloads from the ungated repo if the file is missing
        (voices are small, ~1-5 MB). Returns None if the download fails
        or the name isn't a known builtin voice.
        """
        local_path = self.local_voice_path(voice_name)
        if local_path:
            return local_path
        if voice_name not in BUILTIN_VOICES:
            return None
        logger.info(f"Pocket-TTS: Voice '{voice_name}' not in local folder, downloading…")
        progress = self.download_voice(voice_name)
        for _ in range(60):  # max 30s timeout
            time.sleep(0.5)
            if progress.done or progress.error:
                break
        if progress.error:
            logger.warning(f"Pocket-TTS: Voice download failed: {progress.error}")
            return None
        local_path = self.local_voice_path(voice_name)
        if local_path:
            logger.info(f"Pocket-TTS: Voice '{voice_name}' downloaded to {local_path}")
        else:
            logger.warning(f"Pocket-TTS: Voice '{voice_name}' download finished but file not found")
        return local_path

    def resolve_voice_arg(self) -> str | None:
        """Pick the voice file to load based on the configured source.

        Priority:
          1. voice_source == "clone"  -> the selected clone file
          2. voice_source == "builtin" (or clone missing) -> builtin voice
          3. voice_file (legacy manual override) still wins if it exists
        Returns a path (or builtin name as last resort), or None if nothing
        usable.

        Builtin voices always resolve to a LOCAL .safetensors file when
        possible — pocket-tts's bare-name branch requires the model's
        config origin to be inside the library's own config dir, which
        our temp local config is not (that's the "not loaded from a
        config associated with a language" error).
        """
        clone_path = self.clone_voice_path(self.clone_voice)

        if self.voice_file and os.path.isfile(self.voice_file):
            # Legacy manual override — normalize if it's an audio file
            if self.voice_file.lower().endswith((".wav", ".mp3", ".ogg", ".flac")):
                return self.normalize_clone_audio(self.voice_file)
            return self.voice_file
        if self.voice_source == "clone":
            if clone_path:
                # Normalize to 16-bit mono 24 kHz so pocket-tts's hardcoded
                # int16 WAV reader doesn't mangle 24/32-bit or stereo files.
                return self.normalize_clone_audio(clone_path)
            logger.warning(
                f"Pocket-TTS: voice_source=clone but clone file "
                f"'{self.clone_voice}' not found — falling back to builtin"
            )
        voice_name = self.builtin_voice or "alba"
        local_path = self._ensure_builtin_voice_file(voice_name)
        return local_path if local_path else voice_name

    # ---- Core TTS ----

    def ensure_loaded(self) -> bool:
        """Lazy-load model + voice on first use. Returns True on success."""
        if self._loaded:
            return True

        with self._lock:
            if self._loaded:
                return True

            try:
                from pocket_tts import TTSModel

                logger.info("Pocket-TTS: Loading model…")
                model_path = self.local_model_path()
                if model_path:
                    # Load via a local config so pocket-tts uses our
                    # ungated model file directly (full voice-cloning
                    # variant) instead of trying the gated repo and
                    # silently falling back to the cloning-less one.
                    cfg_path = self._build_local_config(model_path)
                    logger.info(f"Pocket-TTS: Loading model from {model_path}")
                    self.model = TTSModel.load_model(config=cfg_path)
                    try:
                        os.unlink(cfg_path)
                    except OSError:
                        pass
                else:
                    # Model missing locally — auto-download from the ungated
                    # repo (same path as the Download button), then load it.
                    model_path = self._auto_download_model()
                    if model_path:
                        cfg_path = self._build_local_config(model_path)
                        logger.info(f"Pocket-TTS: Loading model from {model_path}")
                        self.model = TTSModel.load_model(config=cfg_path)
                        try:
                            os.unlink(cfg_path)
                        except OSError:
                            pass
                    else:
                        # Fall back to the library default (gated kyutai repo,
                        # or its ungated no-voice-cloning variant). Log an
                        # actionable hint when that fails — the usual causes
                        # are a missing HF token or an unaccepted model gate.
                        logger.warning(
                            "Pocket-TTS: Model not found in data folder or HF cache and "
                            "auto-download failed — using library default (may fall back "
                            "to the gated kyutai/pocket-tts repo, which needs an HF token "
                            "and an accepted model gate)."
                        )
                        try:
                            self.model = TTSModel.load_model()
                        except Exception as load_err:
                            # Actionable token/gate diagnostics: hf:// fetches
                            # from a gated repo without a valid (and accepted)
                            # HF token raise GatedRepoError / 401/403 errors.
                            hint = (
                                "If the ungated repo (lunahr/pocket-tts-ungated) is "
                                "reachable this usually means the gated fallback "
                                "(kyutai/pocket-tts) was hit without an HF token: "
                                "set HF_TOKEN (huggingface-cli login) and accept the "
                                "model gate at https://huggingface.co/kyutai/pocket-tts. "
                                "Alternatively download the model manually to "
                                f"{POCKET_MODEL_DIR}/model.safetensors (209 MB) from "
                                "https://huggingface.co/lunahr/pocket-tts-ungated/resolve/main/languages/english/model.safetensors"
                            )
                            try:
                                from huggingface_hub.utils import (
                                    GatedRepoError,
                                    LocalEntryNotFoundError,
                                )

                                if isinstance(
                                    load_err, (GatedRepoError, LocalEntryNotFoundError)
                                ):
                                    logger.warning(
                                        "Pocket-TTS: HF access problem during gated-repo "
                                        "fallback load: %s: %s — %s",
                                        type(load_err).__name__,
                                        load_err,
                                        hint,
                                    )
                                else:
                                    logger.warning(
                                        "Pocket-TTS: Library-default (gated repo) load "
                                        "failed: %s — %s",
                                        load_err,
                                        hint,
                                    )
                            except ImportError:
                                logger.warning(
                                    "Pocket-TTS: Library-default (gated repo) load "
                                    "failed: %s — %s",
                                    load_err,
                                    hint,
                                )
                            raise
                logger.info(
                    f"Pocket-TTS: Model loaded "
                    f"(voice_cloning={self.model.has_voice_cloning})"
                )

                # Belt-and-braces: point the model's config origin at the
                # library's stock english.yaml. pocket-tts's predefined-voice
                # branch (bare voice names) requires origin to live inside
                # the library's config dir — our temp local config in /tmp
                # fails that check. Voices resolve to local files in
                # practice, but this keeps the bare-name branch working too.
                try:
                    import pocket_tts

                    pkg_file = getattr(pocket_tts, "__file__", None)
                    stock_cfg = Path(pkg_file).parent / "config" / "english.yaml" if pkg_file else None
                    if stock_cfg and stock_cfg.exists():
                        self.model.origin = stock_cfg
                except Exception:
                    pass

                # Determine effective voice source
                voice_arg = self.resolve_voice_arg()
                if voice_arg and os.path.isfile(voice_arg):
                    # Clone file or local .safetensors — use directly
                    logger.info(f"Pocket-TTS: Using voice file: {voice_arg}")
                else:
                    # Builtin voice name — check local folder, auto-download if missing
                    voice_name = voice_arg or "alba"
                    local_path = self.local_voice_path(voice_name)
                    if local_path:
                        voice_arg = local_path
                        logger.info(f"Pocket-TTS: Using local voice: {voice_arg}")
                    elif voice_name in BUILTIN_VOICES:
                        logger.info(f"Pocket-TTS: Voice '{voice_name}' not in local folder, downloading…")
                        progress = self.download_voice(voice_name)
                        # Wait for download to complete (voices are small, ~1-5s)
                        for _ in range(60):  # max 30s timeout
                            time.sleep(0.5)
                            if progress.done or progress.error:
                                break
                        if progress.error:
                            logger.warning(f"Pocket-TTS: Voice download failed: {progress.error}")
                            return False
                        local_path = self.local_voice_path(voice_name)
                        if local_path:
                            voice_arg = local_path
                            logger.info(f"Pocket-TTS: Voice '{voice_name}' downloaded to {voice_arg}")
                        else:
                            voice_arg = voice_name
                            logger.info(f"Pocket-TTS: Falling back to builtin name: {voice_name}")
                    else:
                        voice_arg = voice_name
                        logger.info(f"Pocket-TTS: Using custom voice name: {voice_name}")

                logger.info(f"Pocket-TTS: Loading voice state from: {voice_arg}")
                self.voice_state = self.model.get_state_for_audio_prompt(voice_arg)
                self._active_voice_arg = voice_arg
                logger.info("Pocket-TTS: Voice state loaded")

                self._loaded = True
                logger.info("Pocket-TTS: Ready")
                return True
            except Exception as e:
                logger.warning(f"Pocket-TTS load failed: {e}")
                import traceback
                traceback.print_exc()
                return False

    def reload_voice(self) -> bool:
        """Reload voice state without reloading the model (voice switch)."""
        if not self.model:
            return self.ensure_loaded()

        with self._lock:
            try:
                voice_arg = self.resolve_voice_arg()
                if not voice_arg:
                    logger.warning("Pocket-TTS: No usable voice configured")
                    return False
                if not os.path.isfile(voice_arg):
                    local_path = self.local_voice_path(voice_arg)
                    voice_arg = local_path if local_path else voice_arg

                logger.info(f"Pocket-TTS: Switching voice to: {voice_arg}")
                self.voice_state = self.model.get_state_for_audio_prompt(voice_arg)
                self._active_voice_arg = voice_arg
                return True
            except Exception as e:
                logger.warning(f"Pocket-TTS voice switch failed: {e}")
                return False

    def synthesize(self, text: str, output_path: str) -> bool:
        """Generate audio from text, write WAV to output_path. Returns True on success."""
        with self._lock:
            if not self.ensure_loaded():
                return False

            # Voice may have changed since the state was created
            # (e.g. user switched builtin -> clone in the config UI).
            # Reload the voice state if the resolved voice differs.
            voice_arg = self.resolve_voice_arg()
            if voice_arg and voice_arg != self._active_voice_arg:
                if not self.reload_voice():
                    return False

            try:
                import scipy.io

                # Apply the user-configured cleanup symbols (same behavior as
                # the edge-TTS path). Blank = no cleanup; "~" = legacy default.
                for sym in (s.strip() for s in (self.cleanup_symbols or "").split(",")):
                    if sym:
                        text = text.replace(sym, ".")
                logger.info(f"Pocket-TTS: Synthesizing: '{text}'")

                audio = self.model.generate_audio(self.voice_state, text)
                logger.info(f"Pocket-TTS: Generated {len(audio)} audio samples")

                scipy_path = output_path.replace(".mp3", ".wav")
                scipy.io.wavfile.write(scipy_path, self.model.sample_rate, audio.numpy())
                logger.info(f"Pocket-TTS: Wrote audio to {scipy_path}")

                if scipy_path != output_path and os.path.exists(scipy_path):
                    # The caller (tempfile.mkstemp) pre-creates output_path as an
                    # empty placeholder. On Windows, os.rename() does NOT overwrite
                    # an existing destination (unlike Linux), so clear the stale
                    # placeholder first to avoid WinError 183.
                    if os.path.exists(output_path):
                        os.remove(output_path)
                    os.rename(scipy_path, output_path)
                    logger.info(f"Pocket-TTS: Renamed to {output_path}")

                return True
            except Exception as e:
                logger.warning(f"Pocket-TTS synthesis failed: {e}")
                import traceback
                traceback.print_exc()
                return False


# Module-level singleton — one engine instance per Edgeware++ session
_pocket_engine = None
# In-flight model download tracker (shared across engine instances): the
# download progress object for a download that has started but not finished.
# Lets a second caller (Test Voice poller, ensure_loaded on the session path)
# observe progress without resetting it, and makes download_model() idempotent.
_IN_PROGRESS_DOWNLOAD = None


def get_engine(
    builtin_voice: str = "alba",
    clone_voice: str = "",
    voice_file: str = "",
    voice_source: str = "builtin",
    cleanup_symbols: str = "~",
) -> PocketTTSEngine:
    """Get or create the global Pocket-TTS engine."""
    global _pocket_engine
    if _pocket_engine is None:
        _pocket_engine = PocketTTSEngine(
            builtin_voice, clone_voice, voice_file, voice_source, cleanup_symbols
        )
    else:
        # Update voice refs if changed
        _pocket_engine.builtin_voice = builtin_voice
        _pocket_engine.clone_voice = clone_voice
        _pocket_engine.voice_file = voice_file
        _pocket_engine.voice_source = voice_source
        _pocket_engine.cleanup_symbols = cleanup_symbols
    return _pocket_engine


def reset_engine() -> None:
    """Clear the singleton so next call creates a fresh engine (e.g. after voice change)."""
    global _pocket_engine
    _pocket_engine = None
