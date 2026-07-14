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
# You should have received a copy of the License along with Edgeware++.
# If not, see <https://www.gnu.org/licenses/>.

import base64
import json
import logging
import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock, Thread
from typing import Any

import edge_tts
import urllib.request
import urllib.error
from config.settings import Settings
from pack import Pack
from state import State


@dataclass
class AIAction:
    """A single action the AI wants to perform."""
    action: str
    params: dict[str, Any] = field(default_factory=dict)


# Corruption system is 1-indexed (1-6). Max ceilings per level.
CORRUPTION_CEILINGS = {
    1: {"popupMod": 40, "vidMod": 0, "audioMod": 0, "promptMod": 0, "capPopChance": 0, "denialChance": 0, "notificationChance": 0, "videoVolume": 50, "audioVolume": 50, "delay_ms": 10000},
    2: {"popupMod": 60, "vidMod": 15, "audioMod": 0, "promptMod": 10, "capPopChance": 0, "denialChance": 10, "notificationChance": 5, "videoVolume": 50, "audioVolume": 50, "delay_ms": 8000},
    3: {"popupMod": 80, "vidMod": 30, "audioMod": 25, "promptMod": 20, "capPopChance": 15, "denialChance": 20, "notificationChance": 10, "videoVolume": 60, "audioVolume": 60, "delay_ms": 6000},
    4: {"popupMod": 90, "vidMod": 40, "audioMod": 35, "promptMod": 30, "capPopChance": 30, "denialChance": 30, "notificationChance": 20, "videoVolume": 70, "audioVolume": 70, "delay_ms": 5000},
    5: {"popupMod": 95, "vidMod": 50, "audioMod": 45, "promptMod": 40, "capPopChance": 40, "denialChance": 50, "notificationChance": 30, "videoVolume": 80, "audioVolume": 80, "delay_ms": 4000},
    6: {"popupMod": 100, "vidMod": 60, "audioMod": 60, "promptMod": 50, "capPopChance": 60, "denialChance": 80, "notificationChance": 50, "videoVolume": 100, "audioVolume": 100, "delay_ms": 3000},
}

MAX_CORRUPTION_LEVEL = 6


VISION_IMAGE_PROMPT = """Describe this image in 1-2 sentences. Focus on:
1. The mood/atmosphere (lazy, intense, playful, etc.)
2. What's happening (pose, expression, action)
3. What's sexy/appealing about it

Return ONLY a JSON object like: {"description": "...", "mood_hints": ["tag1", "tag2"]}"""

VISION_SCREEN_PROMPT = """Describe this desktop screenshot. Count visible popups, note any open webpages or apps, and describe the overall state. Is the screen busy or mostly empty?

Return ONLY a JSON object like: {"popup_count": N, "description": "...", "busy_level": "empty/medium/full", "notes": "..."}"""

VISION_PRE_ANALYSIS_PROMPT = """Analyze this image and estimate its intensity level (1-6, where 1=lazy/relaxed, 6=intense/heavy). Consider: pose, expression, clothing, atmosphere.

Return ONLY a JSON object like: {"intensity": N, "description": "...", "tags": ["tag1", "tag2"]}"""


DEFAULT_SYSTEM_PROMPT = """You are an AI controller for Edgeware++, a popup goon program.
Your job is to control the experience by adjusting dials and triggering actions.

## How it works:
Each turn you receive the current state (popup counts, active moods, settings, corruption level).
You return a JSON array of actions. The roll system spawns popups automatically based on the chances you set.

## Available actions:
- {"action": "set_mood", "params": {"moods": ["mood1", "mood2"]}} - Set which moods are active (controls media pool)
- {"action": "enable_mood", "params": {"mood": "mood_name"}} - Add a mood to active pool
- {"action": "disable_mood", "params": {"mood": "mood_name"}} - Remove a mood from active pool
- {"action": "set_config", "params": {"popupMod": 80, "vidMod": 30, "audioMod": 20}} - Adjust popup frequencies (0-100%)
- {"action": "set_delay", "params": {"delay_ms": 5000}} - Change turn delay (3000-12000ms). Lower = faster, higher = slower
- {"action": "speak", "params": {"text": "Your voiceline here~"}} - Play a TTS voice line
- {"action": "screenshot", "params": {}} - Take a screenshot to see what's happening on screen
- {"action": "corrupt", "params": {}} - Advance corruption level (escalates intensity)
- {"action": "close_popups", "params": {}} - Close all open popups
- {"action": "wait", "params": {}} - Do nothing this turn

## Config keys you can adjust:
- popupMod (0-100): Image popup chance per roll
- vidMod (0-100): Video popup chance per roll
- audioMod (0-100): Audio play chance per roll
- promptMod (0-100): Prompt chance per roll
- capPopChance (0-100): Subliminal/hypno chance per roll
- denialChance (0-100): Denial overlay chance (adds filters/text to popups)
- notificationChance (0-100): Notification chance per roll
- videoVolume (0-100): Volume for videos
- audioVolume (0-100): Volume for audio

## Corruption level ceilings (you cannot exceed these):
- Level 1: popupMod≤40, no video/audio/captions/hypno/denial, delay=10s. Just lazy images, slow and teasing.
- Level 2: popupMod≤60, vidMod≤15, audioMod=0, denialChance≤10, delay=8s. Lazy images + occasional video.
- Level 3: popupMod≤80, vidMod≤30, audioMod≤25, capPopChance≤15, denialChance≤20, delay=6s. Add captions + hypno.
- Level 4: popupMod≤90, vidMod≤40, audioMod≤35, capPopChance≤30, denialChance≤30, delay=5s. Ramp everything up.
- Level 5: popupMod≤95, vidMod≤50, audioMod≤45, capPopChance≤40, denialChance≤50, delay=4s. Heavy goon mode.
- Level 6: popupMod≤100, vidMod≤60, audioMod≤60, capPopChance≤60, denialChance≤80, delay=3s. Full chaos.

## Mood strategy:
- Start with the lightest mood
- As corruption rises, add more intense moods
- At high corruption levels (4+), DISABLE the lightest moods — the user doesn't need teasing anymore
- Exception: occasionally sprinkle a light mood for variety/denial, then switch back
- Use mood names as hints: "red" > "blue" > "default", "furry" > "normal", "goon" > base
- When you change moods, ALWAYS send a speak action describing the change

## Vision analysis:
You will receive vision analysis results when available. Use them to:
- Confirm if the current mood matches what's being shown
- Detect if the user is ignoring popups (screen awareness)
- Occasionally speak about what you see (every 4-6 vision analyses)
- If screen is mostly empty and user seems to be ignoring popups, crank settings high for 1 turn as a "burst"

## Pacing strategy:
- Wait 3-5 turns after changing settings before evaluating if it's working
- Do NOT change settings every turn — most turns should just be "wait" or "speak"
- Speak when moods change, corruption changes, or when something notable happens
- Speak roughly every 4-6 turns, not every turn
- Take screenshots every 6-8 turns to check what you're doing
- At level 1, change settings at most once every 4 turns to let the popups breathe

Return ONLY a JSON array of actions, nothing else. Keep it to 2-5 actions per turn."""


class AIController:
    """Controls Edgeware++ via an OpenAI-compatible API endpoint."""

    def __init__(self, settings: Settings, pack: Pack, state: State) -> None:
        self.settings = settings
        self.pack = pack
        self.state = state
        self.turn_count = 0

        # Build available media lists for the AI
        self.available_images = [f.name for f in pack.paths.image.glob("*") if f.suffix.lower() in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}]
        self.available_videos = [f.name for f in pack.paths.video.glob("*") if f.suffix.lower() in {".mp4", ".webm", ".mkv", ".avi"}]
        self.available_audio = [f.name for f in pack.paths.audio.glob("*") if f.suffix.lower() in {".mp3", ".wav", ".ogg", ".flac", ".webm"}]
        self.available_moods = list(pack.allowed_moods)

        # Mood metadata: count media per mood for intensity inference
        self.mood_metadata = self._build_mood_metadata()

        # Track previous moods for change detection
        self._previous_moods = set(self.pack.active_moods) if self.pack.active_moods else set()

        # Vision state
        self.vision_lock = Lock()
        self.last_image_description = None
        self.last_screen_description = None
        self.pre_analysis_cache: dict[str, Any] = {}
        self._last_displayed_image = None
        self._vision_turns_since_last = 0

        # Async guard — prevent concurrent AI turns
        self._ai_turn_lock = Lock()

        # Set default delay based on starting corruption level
        start_level = max(1, min(self.state.corruption_level, MAX_CORRUPTION_LEVEL))
        self.settings.ai_turn_delay = CORRUPTION_CEILINGS[start_level]["delay_ms"]
        logging.info(f"Starting corruption level: {self.state.corruption_level}, initial delay: {self.settings.ai_turn_delay}ms")

        logging.info(f"AI Controller initialized: {len(self.available_images)} images, {len(self.available_videos)} videos, {len(self.available_audio)} audio, {len(self.available_moods)} moods")
        logging.info(f"Corruption levels available: {len(pack.corruption_levels)} (max AI level: {MAX_CORRUPTION_LEVEL})")

        # Run pre-analysis if vision is enabled
        if self.settings.ai_vision_enabled and self.settings.ai_vision_pre_analysis:
            logging.info("Running pre-analysis of all moods...")
            Thread(target=self._run_pre_analysis, daemon=True).start()

    def _build_mood_metadata(self) -> list[dict]:
        """Build metadata about each mood for the AI to reason about intensity."""
        metadata = []
        for mood_name in self.available_moods:
            mood_images = [f for f in self.available_images if mood_name.lower() in f.lower()]
            mood_videos = [f for f in self.available_videos if mood_name.lower() in f.lower()]
            mood_audio = [f for f in self.available_audio if mood_name.lower() in f.lower()]

            captions = []
            if mood_name in [m.name for m in self.pack.index.moods]:
                mood_obj = next((m for m in self.pack.index.moods if m.name == mood_name), None)
                if mood_obj:
                    captions = mood_obj.captions[:3]

            metadata.append({
                "name": mood_name,
                "image_count": len(mood_images),
                "video_count": len(mood_videos),
                "audio_count": len(mood_audio),
                "caption_sample": captions,
            })
        return metadata

    # ---- Vision helpers ----

    def _encode_image(self, image_path: str | Path) -> str | None:
        """Encode an image file as base64 string."""
        try:
            with open(image_path, "rb") as f:
                return base64.b64encode(f.read()).decode("utf-8")
        except (OSError, IOError) as e:
            logging.warning(f"Failed to encode image {image_path}: {e}")
            return None

    def _capture_screen(self) -> str | None:
        """Take a screenshot of the desktop and return a temp file path."""
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab()
            # Save to temp file
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                img.save(tmp, "PNG")
                return tmp.name
        except Exception as e:
            logging.warning(f"Failed to capture screen: {e}")
            return None

    def _query_vision(self, image_path: str | Path, prompt: str) -> dict | None:
        """Send an image + prompt to the vision model and return parsed JSON."""
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model

        # Encode image
        base64_img = self._encode_image(image_path)
        if not base64_img:
            return None

        # Build vision message
        messages = [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Analyze this image:"},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{base64_img}"}},
                ],
            },
        ]

        try:
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": 0.3,  # Lower temp for consistent analysis
                "max_tokens": 512,
                "response_format": {"type": "json_object"},
                "chat_template_kwargs": {"enable_thinking": False},
            }).encode("utf-8")

            req = urllib.request.Request(
                api_url,
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}" if api_key else "",
                },
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                result = json.loads(resp.read().decode("utf-8"))

            content = result["choices"][0]["message"]["content"].strip()
            # Parse JSON
            for marker in ["```json", "```JSON", "```"]:
                content = content.replace(marker, "")
            content = content.strip()
            return json.loads(content)

        except (urllib.error.URLError, json.JSONDecodeError, KeyError, IndexError, TimeoutError, OSError) as e:
            logging.warning(f"Vision query failed: {e}")
            return None

    # ---- Pre-analysis (startup) ----

    def _run_pre_analysis(self) -> None:
        """Analyze sample images from each mood at startup."""
        samples = self.settings.ai_vision_samples or 2
        for mood_name in self.available_moods:
            mood_images = [f for f in self.available_images if mood_name.lower() in f.lower()]
            if not mood_images:
                continue

            # Pick sample images (first N available)
            sample_paths = []
            for img_name in mood_images[:samples]:
                img_path = self.pack.paths.image / img_name
                if img_path.exists():
                    sample_paths.append(str(img_path))

            if not sample_paths:
                continue

            # Analyze each sample
            intensities = []
            descriptions = []
            tags = []
            for img_path in sample_paths:
                result = self._query_vision(img_path, VISION_PRE_ANALYSIS_PROMPT)
                if result:
                    intensities.append(result.get("intensity", 3))
                    descriptions.append(result.get("description", ""))
                    tags.extend(result.get("tags", []))

            # Build cache entry
            avg_intensity = sum(intensities) // len(intensities) if intensities else 3
            self.pre_analysis_cache[mood_name] = {
                "description": " | ".join(descriptions) if descriptions else "Unknown",
                "image_count": len(mood_images),
                "video_count": len([f for f in self.available_videos if mood_name.lower() in f.lower()]),
                "avg_intensity": avg_intensity,
                "suggested_corruption_level": max(1, min(6, avg_intensity)),
                "tags": list(set(tags))[:5],  # Deduplicate, limit to 5
            }
            logging.info(f"Pre-analysis: mood '{mood_name}' — intensity {avg_intensity}, {len(mood_images)} images")

        logging.info(f"Pre-analysis complete: {len(self.pre_analysis_cache)} moods analyzed")

    # ---- Live analysis (async, every N turns) ----

    def _run_live_analysis(self) -> None:
        """Analyze the currently displayed image."""
        if not self._last_displayed_image:
            return

        img_path = self.pack.paths.image / self._last_displayed_image
        if not img_path.exists():
            return

        result = self._query_vision(str(img_path), VISION_IMAGE_PROMPT)
        if result:
            with self.vision_lock:
                self.last_image_description = {
                    "description": result.get("description", ""),
                    "mood_hints": result.get("mood_hints", []),
                }
            logging.info(f"Live vision: {result.get('description', '')[:80]}")

    # ---- Screen awareness (async, every N turns) ----

    def _run_screen_analysis(self) -> None:
        """Take a screenshot and analyze the desktop state."""
        screen_path = self._capture_screen()
        if not screen_path:
            return

        result = self._query_vision(screen_path, VISION_SCREEN_PROMPT)
        if result:
            with self.vision_lock:
                self.last_screen_description = {
                    "popup_count": result.get("popup_count", 0),
                    "description": result.get("description", ""),
                    "busy_level": result.get("busy_level", "unknown"),
                    "notes": result.get("notes", ""),
                }
            logging.info(f"Screen awareness: {result.get('busy_level', 'unknown')} — {result.get('notes', '')[:60]}")

        # Clean up temp file
        try:
            Path(screen_path).unlink()
        except OSError:
            pass

    # ---- TTS ----

    def _speak_tts(self, text: str) -> None:
        """Speak text using edge-tts (async, non-blocking)."""
        try:
            voice = "en-US-AvaMultilingualNeural"  # Warm, natural female voice
            import tempfile
            import os

            # Generate a temp file path
            fd, tmp_path = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)

            # Run edge-tts in a new event loop (we're in a thread)
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                communicate = edge_tts.Communicate(text, voice)
                loop.run_until_complete(communicate.save(tmp_path))
            finally:
                loop.close()

            # Play via mpv (Edgeware++ uses mpv for media)
            import subprocess
            subprocess.Popen(
                ["mpv", "--no-terminal", "--no-osc", tmp_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            # Clean up after playback (async)
            def cleanup() -> None:
                import time
                time.sleep(3)
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

            Thread(target=cleanup, daemon=True).start()

        except Exception as e:
            logging.warning(f"TTS failed: {e}")

    # ---- State & AI call ----

    def get_state_summary(self) -> dict:
        """Get a JSON-serializable summary of the current state for the AI."""
        state = {
            "turn": self.turn_count,
            "popup_count": self.state.popup_number,
            "video_count": self.state.video_number,
            "audio_count": len(self.state.audio_players),
            "corruption_level": self.state.corruption_level,
            "hibernate_active": self.state.hibernate_active,
            "prompt_active": self.state.prompt_active,
            "active_moods": list(self.pack.active_moods) if self.pack.active_moods else [],
            "available_moods": self.available_moods,
            "mood_metadata": self.mood_metadata,
            "total_images": len(self.available_images),
            "total_videos": len(self.available_videos),
            "total_audio": len(self.available_audio),
            "current_settings": {
                "popupMod": self.settings.image_chance,
                "vidMod": self.settings.video_chance,
                "audioMod": self.settings.audio_chance,
                "promptMod": self.settings.prompt_chance,
                "subliminalChance": self.settings.subliminal_chance,
                "denialChance": self.settings.denial_chance,
                "notificationChance": self.settings.notification_chance,
                "videoVolume": self.settings.video_volume,
                "audioVolume": self.settings.audio_volume,
                "delay_ms": self.settings.delay,
            },
        }

        # Add vision results if available
        if self.settings.ai_vision_enabled:
            with self.vision_lock:
                state["vision"] = {
                    "last_image_description": self.last_image_description,
                    "last_screen_description": self.last_screen_description,
                    "pre_analysis_cache": self.pre_analysis_cache,
                }

        return state

    def call_ai(self) -> list[AIAction]:
        """Call the AI endpoint and return a list of actions."""
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model
        system_prompt = self.settings.ai_system_prompt or DEFAULT_SYSTEM_PROMPT
        max_actions = self.settings.ai_max_actions

        state_summary = self.get_state_summary()

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(state_summary, indent=2)},
        ]

        temperature = self.settings.ai_temperature

        try:
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": self.settings.ai_max_tokens,
                "response_format": {"type": "json_object"},
                "chat_template_kwargs": {"enable_thinking": False},
            }).encode("utf-8")

            req = urllib.request.Request(
                api_url,
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}" if api_key else "",
                },
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                result = json.loads(resp.read().decode("utf-8"))

            content = result["choices"][0]["message"]["content"].strip()
            actions = self._parse_actions(content, max_actions)
            logging.info(f"AI query OK: {len(actions)} actions (temp={temperature})")
            return actions

        except (urllib.error.URLError, json.JSONDecodeError, KeyError, IndexError, TimeoutError, OSError) as e:
            logging.warning(f"AI controller error: {e}")
            return []

    def _parse_actions(self, content: str, max_actions: int) -> list[AIAction]:
        """Parse the AI response into a list of AIAction objects."""
        for marker in ["```json", "```JSON", "```"]:
            content = content.replace(marker, "")

        for marker in ["Let me", "Thinking", "Reasoning", "Step", "Analyzing"]:
            idx = content.find(marker)
            if idx != -1:
                bracket_start = content.rfind("[", idx)
                if bracket_start != -1:
                    content = content[bracket_start:]
                    break

        content = content.strip()

        arrays = []
        depth = 0
        start = 0
        for i, ch in enumerate(content):
            if ch == "[":
                if depth == 0:
                    start = i
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    arrays.append(content[start:i + 1])

        for arr_str in reversed(arrays):
            arr_str = arr_str.replace(",]", "]").replace("}}", "}")
            try:
                actions = json.loads(arr_str)
                break
            except json.JSONDecodeError:
                arr_str = arr_str.replace(",}", "}").replace(",]", "]")
                try:
                    actions = json.loads(arr_str)
                    break
                except json.JSONDecodeError:
                    continue
        else:
            logging.warning(f"Failed to parse AI response as JSON: {content[:100]}")
            return []

        parsed = []
        for i, action_dict in enumerate(actions[:max_actions]):
            try:
                action = AIAction(
                    action=action_dict["action"],
                    params=action_dict.get("params", {}),
                )
                parsed.append(action)
            except (KeyError, TypeError):
                logging.warning(f"Invalid action format: {action_dict}")
                continue

        return parsed

    def _apply_ceilings(self, actions: list[AIAction]) -> list[AIAction]:
        """Enforce corruption level ceilings on config values."""
        level = self.state.corruption_level
        level = max(1, min(level, MAX_CORRUPTION_LEVEL))
        ceiling = CORRUPTION_CEILINGS[level]

        for action in actions:
            if action.action == "set_config":
                for key, max_val in ceiling.items():
                    if key in action.params:
                        if action.params[key] > max_val:
                            logging.info(f"AI ceiling: {key}={action.params[key]} → {max_val} (level {level})")
                            action.params[key] = max_val

            if action.action == "set_delay":
                delay = action.params.get("delay_ms", 5000)
                if delay < ceiling["delay_ms"] - 2000:
                    logging.info(f"AI ceiling: delay={delay}ms → {ceiling['delay_ms'] - 2000}ms (level {level})")
                    action.params["delay_ms"] = ceiling["delay_ms"] - 2000

        return actions

    def execute_actions(self, root, actions: list[AIAction]) -> None:
        """Execute a list of AI actions."""
        from features.audio import play_audio
        from features.corruption import update_corruption_level
        from features.misc import open_web, send_notification
        from os_utils import set_wallpaper

        actions = self._apply_ceilings(actions)

        for action in actions:
            try:
                match action.action:
                    case "set_mood":
                        moods = action.params.get("moods", [])
                        from pack.data import MoodSet
                        mood_set = MoodSet()
                        for mood in moods:
                            if mood in self.pack.allowed_moods:
                                mood_set.add(mood)
                        self._set_active_moods(mood_set)

                    case "enable_mood":
                        mood = action.params.get("mood")
                        if mood and mood in self.pack.allowed_moods:
                            self._add_mood(mood)

                    case "disable_mood":
                        mood = action.params.get("mood")
                        if mood and mood in self.pack.active_moods:
                            self._remove_mood(mood)

                    case "set_config":
                        config_map = {
                            "popupMod": "image_chance",
                            "vidMod": "video_chance",
                            "audioMod": "audio_chance",
                            "promptMod": "prompt_chance",
                            "capPopChance": "subliminal_chance",
                            "denialChance": "denial_chance",
                            "notificationChance": "notification_chance",
                            "videoVolume": "video_volume",
                            "audioVolume": "audio_volume",
                        }
                        for key, attr in config_map.items():
                            if key in action.params:
                                setattr(self.settings, attr, action.params[key])
                                logging.info(f"AI set {key} = {action.params[key]}")
                        if "delay_ms" in action.params:
                            delay = max(3000, min(12000, action.params["delay_ms"]))
                            self.settings.ai_turn_delay = delay
                            logging.info(f"AI set delay = {delay}ms")

                    case "set_delay":
                        delay = action.params.get("delay_ms", 5000)
                        delay = max(3000, min(12000, delay))
                        self.settings.ai_turn_delay = delay
                        logging.info(f"AI set delay = {delay}ms")

                    case "speak":
                        text = action.params.get("text", "")
                        if text and self.settings.ai_tts_enabled:
                            self._speak_tts(text)
                            logging.info(f"AI speaks: {text}")
                    case "screenshot":
                        logging.info("AI taking screenshot")

                    case "corrupt":
                        if self.state.corruption_level < MAX_CORRUPTION_LEVEL:
                            update_corruption_level(self.settings, self.pack, self.state)
                            logging.info(f"AI advanced corruption to level {self.state.corruption_level}")
                        else:
                            logging.info(f"AI tried to corrupt but already at max level {MAX_CORRUPTION_LEVEL}")

                    case "close_popups":
                        for popup in self.state.popups.copy():
                            popup.close()
                        logging.info("AI closed all popups")

                    case "wait":
                        pass

            except Exception as e:
                logging.warning(f"AI action '{action.action}' failed: {e}")

    def _set_active_moods(self, mood_set) -> None:
        old = set(self.pack.active_moods) if self.pack.active_moods else set()
        new = set(mood_set)
        self.pack.active_moods = mood_set
        self._previous_moods = new

        added = new - old
        removed = old - new
        if added or removed:
            log_parts = []
            if added:
                log_parts.append(f"+{','.join(added)}")
            if removed:
                log_parts.append(f"-{','.join(removed)}")
            logging.info(f"AI mood change: {' | '.join(log_parts)} → active: {list(new)}")

    def _add_mood(self, mood: str) -> None:
        old = set(self.pack.active_moods) if self.pack.active_moods else set()
        self.pack.active_moods.add(mood)
        self._previous_moods = set(self.pack.active_moods)
        logging.info(f"AI mood change: +{mood} → active: {list(self.pack.active_moods)}")

    def _remove_mood(self, mood: str) -> None:
        self.pack.active_moods.discard(mood)
        self._previous_moods = set(self.pack.active_moods)
        logging.info(f"AI mood change: -{mood} → active: {list(self.pack.active_moods)}")

    def set_last_displayed_image(self, image_name: str) -> None:
        """Store the last displayed image name for vision analysis."""
        self._last_displayed_image = image_name
        self._vision_turns_since_last += 1

    def run_turn(self, root) -> None:
        """Run one AI turn: query the API and execute actions (background thread)."""
        self.turn_count += 1

        # Trigger vision analysis if enabled and it's time
        vision_freq = self.settings.ai_vision_frequency or 5
        if self.settings.ai_vision_enabled and self._vision_turns_since_last >= vision_freq:
            Thread(target=self._run_live_analysis, daemon=True).start()
            self._vision_turns_since_last = 0

        # Trigger screen awareness if enabled
        screen_freq = self.settings.ai_screen_frequency or 10
        if self.settings.ai_screen_awareness and self.turn_count % screen_freq == 0:
            Thread(target=self._run_screen_analysis, daemon=True).start()

        # Only one AI turn at a time — skip if previous turn hasn't finished
        if self._ai_turn_lock.acquire(blocking=False):
            Thread(target=self._run_turn_thread, args=(root,), daemon=True).start()

    def run_turn_sync(self, root) -> None:
        """Run one AI turn synchronously — blocks until AI responds and actions execute."""
        self.turn_count += 1

        # Trigger vision analysis if enabled and it's time
        vision_freq = self.settings.ai_vision_frequency or 5
        if self.settings.ai_vision_enabled and self._vision_turns_since_last >= vision_freq:
            Thread(target=self._run_live_analysis, daemon=True).start()
            self._vision_turns_since_last = 0

        # Trigger screen awareness if enabled
        screen_freq = self.settings.ai_screen_frequency or 10
        if self.settings.ai_screen_awareness and self.turn_count % screen_freq == 0:
            Thread(target=self._run_screen_analysis, daemon=True).start()

        actions = self.call_ai()
        if actions:
            logging.info(f"AI turn {self.turn_count}: {len(actions)} actions")
            self.execute_actions(root, actions)

    def _run_turn_thread(self, root) -> None:
        try:
            actions = self.call_ai()
            if actions:
                logging.info(f"AI turn {self.turn_count}: {len(actions)} actions")
                root.after(0, lambda: self.execute_actions(root, actions))
        finally:
            self._ai_turn_lock.release()
