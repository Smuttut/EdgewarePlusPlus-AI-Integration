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

"""HTTP client for a user-hosted audio.cpp server (audiocpp_server).

audio.cpp is a pure C++ inference framework (github.com/0xShug0/audio.cpp)
whose standalone server exposes an OpenAI-compatible API. The user builds
the binary, writes a server.json (host/port/backend/models) and runs it
somewhere — this client just talks to it. Only stdlib modules are used so
no requirements.txt change is needed.

Endpoints used:
    GET  /health                      -> {"status": "ok"}
    GET  /v1/models                   -> OpenAI-style list of configured model ids
    GET  /v1/audio/voices?model=<id>  -> {"voices": [ids]} for the client voice picker
    POST /v1/audio/speech             -> audio/wav bytes

Every function fails soft: it logs and returns a falsy value (False/None/[])
instead of raising, so a missing or wedged server can never crash a TTS path.
Text arrives pre-cleaned by the call sites (_clean_tts_symbols) — parity with
the other TTS engines — so the client never edits the payload text.
"""

import base64
import json
import logging
import os
import time
import urllib.parse
import urllib.request
import wave

# Server hard cap for base64 inline voice references: 5 MiB decoded.
# Longer samples are downmixed locally (mono 16 kHz s16le) before upload.
MAX_CLONE_REF_BYTES = 5 * 1024 * 1024

# The server default busy_timeout_ms is 300000 (a wedged GPU parks a worker
# for 5 min); requests may shorten it. 60 s is plenty for local realtime
# synthesis and keeps a stuck request from holding the TTS thread.
BUSY_TIMEOUT_MS = 60000


def _get(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def normalize_base_url(url: str) -> str:
    """Strip whitespace and trailing slashes from a server base URL."""
    return (url or "").strip().rstrip("/")


def _is_local_host(base_url: str) -> bool:
    """True when the server runs on this machine (voice_ref can be a plain path)."""
    try:
        host = (urllib.parse.urlsplit(normalize_base_url(base_url)).hostname or "").lower()
    except ValueError:
        return False
    return host in ("localhost", "127.0.0.1", "::1")


def health(base_url: str, timeout: float = 3) -> bool:
    """GET /health — True when the server answers, False for any error."""
    try:
        data = _get(f"{normalize_base_url(base_url)}/health", timeout)
        return bool(data) and data.get("status") == "ok"
    except Exception as e:
        logging.warning(f"TTS [audiocpp]: server unreachable at {base_url} — {e}")
        return False


def list_models(base_url: str, timeout: float = 3) -> list[str]:
    """GET /v1/models — configured model ids (OpenAI-style). [] on any error."""
    try:
        data = _get(f"{normalize_base_url(base_url)}/v1/models", timeout)
        models = data.get("data", [])
        return [str(m.get("id")) for m in models if isinstance(m, dict) and m.get("id")]
    except Exception as e:
        logging.warning(f"TTS [audiocpp]: model list failed at {base_url} — {e}")
        return []


def list_voices(base_url: str, model: str, timeout: float = 3) -> list[str]:
    """GET /v1/audio/voices?model=<id> — voice ids for the picker. [] on error."""
    try:
        data = _get(
            f"{normalize_base_url(base_url)}/v1/audio/voices?model={urllib.parse.quote(model or '')}",
            timeout,
        )
        return [str(v) for v in data.get("voices", []) if str(v).strip()]
    except Exception as e:
        logging.warning(f"TTS [audiocpp]: voice list failed for model {model!r} at {base_url} — {e}")
        return []


def model_params(base_url: str, model: str, timeout: float = 3) -> list[dict]:
    """GET /v1/models?include_params=true → the selected model's declared request-option rows.

    Rows are "as the spec writes them": name/type/required/description and
    default/min/max where given. [] on any error, when the model id is unknown
    (older server builds without include_params), or when the model declares no
    request options (e.g. pocket_tts).
    """
    try:
        data = _get(f"{normalize_base_url(base_url)}/v1/models?include_params=true", timeout)
        for m in data.get("data", []):
            if isinstance(m, dict) and str(m.get("id", "")) == (model or ""):
                params = m.get("params")
                return [p for p in params if isinstance(p, dict)] if isinstance(params, list) else []
        return []
    except Exception as e:
        logging.warning(f"TTS [audiocpp]: model params failed for {model!r} at {base_url} — {e}")
        return []


def param_default(params: list[dict], *names: str):
    """First declared `default` value among params whose name is in names.

    None when no listed param declares a default (or params is empty). Numeric
    types (or already-numeric values) come back as float; everything else as str
    — spec defaults may be strings like "0.9" depending on the model spec format.
    """
    for p in params or []:
        if str(p.get("name", "")) in names:
            val = p.get("default")
            if val is None:
                return None
            ptype = str(p.get("type", "")).lower()
            if ptype in ("float", "double", "number", "int", "integer") or isinstance(val, (int, float)):
                try:
                    return float(val)
                except (TypeError, ValueError):
                    return None
            return str(val)
    return None


def _downmix_clone_reference(raw: bytes) -> bytes | None:
    """Compress an oversized reference wav to mono 16 kHz s16le in memory.

    The server caps base64 voice references at 5 MiB decoded. A 16 kHz mono
    s16le wav fits ~160 s per 5 MiB, so this only ever fires on long or
    high-rate samples. Returns None when the sample is not a decodable WAV
    (rare formats like ogg/mp3 must be converted by the user).
    """
    import io

    try:
        with wave.open(io.BytesIO(raw), "rb") as src:
            if src.getsampwidth() != 2:
                # 8-bit / 32-bit: reinterpret through float for correct scaling
                try:
                    import array

                    samples = src.readframes(src.getnframes())
                    width = src.getsampwidth()
                    if width == 1:
                        arr = array.array("B", samples)
                        frames = [s - 128 for s in arr]
                    else:
                        a = array.array("i" if width == 4 else "h", samples)
                        div = 2 ** (8 * width - 1)
                        frames = [max(-32768, min(32767, s // div)) for s in a]
                except Exception:
                    return None
            else:
                samples = src.readframes(src.getnframes())
                import array

                frames = list(array.array("h", samples))
    except Exception as e:
        logging.warning(f"TTS [audiocpp]: reference wav not decodable for downmix — {e}")
        return None

    n_ch = src.getnchannels()
    n_ch = max(1, n_ch)
    if n_ch > 1:  # mono mix: average the channels
        frames = [sum(frames[i * n_ch:(i + 1) * n_ch]) // n_ch for i in range(len(frames) // n_ch)]
    src_rate = src.getframerate() or 16000
    if src_rate != 16000:  # linear resample to 16 kHz
        out_n = int(len(frames) * 16000 / src_rate)
        frames = [int(frames[min(len(frames) - 1, i * src_rate // 16000)]) for i in range(out_n)]
    import array

    data = array.array("h", frames).tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as dst:
        dst.setnchannels(1)
        dst.setsampwidth(2)
        dst.setframerate(16000)
        dst.writeframes(data)
    return buf.getvalue()


def _resolve_voice_ref(base_url: str, wav_path: str) -> dict:
    """Pick the voice_ref wire form: plain path when the server is on this
    machine (zero-copy), otherwise an inline base64 object. Samples that would
    exceed the 5 MiB base64 cap are downmixed first."""
    if _is_local_host(base_url):
        return {"type": "path", "path": wav_path}
    with open(wav_path, "rb") as f:
        raw = f.read()
    if len(raw) > MAX_CLONE_REF_BYTES:
        logging.info(
            f"TTS [audiocpp]: reference sample {len(raw)} bytes > 5 MiB cap — downmixing to mono 16 kHz"
        )
        packed = _downmix_clone_reference(raw)
        if packed is not None:
            raw = packed
    if len(raw) > MAX_CLONE_REF_BYTES:
        raise ValueError(
            f"clone sample still {len(raw)} bytes after downmixing — shorten the sample "
            f"(≤ ~150 s at 16 kHz mono fits the server's 5 MiB cap)"
        )
    return {"type": "base64", "data": base64.b64encode(raw).decode("ascii")}


def synthesize(
    base_url: str,
    model: str,
    voice: str,
    text: str,
    out_path: str,
    timeout: float = 120,
    clone_ref_path: str | None = None,
    reference_text: str = "",
    speed: float | None = None,
    temperature: float | None = None,
    instruction: str = "",
) -> bool:
    """POST /v1/audio/speech and write the WAV to out_path.

    Voice resolution (server-side precedence): clone_ref_path wins over voice;
    voice "" omits the field and the server applies its own default preset.
    speed/temperature/instruction are model-specific and off by default (None/""):
    when unset the fields are absent from the JSON, so models without the option
    can't reject the request. speed rides top-level (OpenAI shape); temperature and
    instruction ride in the per-model "options" object.
    Returns True on a non-empty WAV, False on any failure (logged, never raised).
    """
    base = normalize_base_url(base_url)
    if not base:
        logging.warning("TTS [audiocpp]: no server URL configured — skipping")
        return False
    if clone_ref_path and not os.path.isfile(clone_ref_path):
        logging.warning(f"TTS [audiocpp]: clone sample not found — {clone_ref_path!r}")
        return False
    if not (text or "").strip():
        return False
    payload: dict = {"model": model or "pocket-tts", "input": text, "busy_timeout_ms": BUSY_TIMEOUT_MS}
    if clone_ref_path:
        try:
            payload["voice_ref"] = _resolve_voice_ref(base, clone_ref_path)
        except Exception as e:
            logging.warning(f"TTS [audiocpp]: could not read clone sample {clone_ref_path!r} — {e}")
            return False
        if reference_text:
            payload["reference_text"] = reference_text
    elif voice:
        payload["voice"] = voice
    if speed is not None and speed > 0:
        payload["speed"] = speed
    options: dict = {}
    if temperature is not None and temperature > 0:
        options["temperature"] = temperature
    if instruction:
        options["instruction"] = instruction
    if options:
        payload["options"] = options
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/v1/audio/speech",
        data=body,
        headers={"Content-Type": "application/json", "Accept": "audio/wav"},
        method="POST",
    )
    start = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            audio = resp.read()
        if not audio:
            logging.warning("TTS [audiocpp]: server returned an empty response")
            return False
        with open(out_path, "wb") as f:
            f.write(audio)
        elapsed = time.time() - start
        logging.info(f"TTS [audiocpp]: synthesized in {elapsed:.2f}s ({len(audio)} bytes)")
        return True
    except Exception as e:
        logging.warning(f"TTS [audiocpp]: synthesis failed at {base} after {time.time() - start:.2f}s — {e}")
        return False
