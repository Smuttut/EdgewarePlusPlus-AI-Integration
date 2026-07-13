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

import json
import logging
from dataclasses import dataclass, field
from typing import Any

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
- {"action": "set_delay", "params": {"delay_ms": 5000}} - Change turn delay (2000-10000ms). Lower = faster, higher = slower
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
- notificationChance (0-100): Notification chance per roll
- videoVolume (0-100): Volume for videos
- audioVolume (0-100): Volume for audio

## Pacing strategy:
- Start gentle: popupMod=60, vidMod=10, audioMod=10, delay=6000
- Wait 2-3 turns after changing settings before evaluating if it's working
- Do NOT change settings every turn — most turns should just be "wait" or "speak"
- Only speak when something meaningful happens. Silence is more unsettling than constant chatter
- Speak roughly every 3-5 turns, not every turn
- Take screenshots every 5-8 turns to check what you're doing

## Escalation brackets:
- Corruption 0-1: popupMod=50-70, vidMod=10, audioMod=10, delay=6000, 1-2 moods
- Corruption 2-3: popupMod=70-90, vidMod=25-40, audioMod=20-30, delay=4000, 3 moods
- Corruption 4-5: popupMod=95-100, vidMod=50, audioMod=40, delay=2500, all moods active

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

        # Screenshot storage
        self.last_screenshot = None

    def _build_mood_metadata(self) -> list[dict]:
        """Build metadata about each mood for the AI to reason about intensity."""
        metadata = []
        for mood_name in self.available_moods:
            # Count media files associated with this mood (filenames are already strings)
            mood_images = [f for f in self.available_images if mood_name.lower() in f.lower()]
            mood_videos = [f for f in self.available_videos if mood_name.lower() in f.lower()]
            mood_audio = [f for f in self.available_audio if mood_name.lower() in f.lower()]

            # Get captions if available
            captions = []
            if mood_name in [m.name for m in self.pack.index.moods]:
                mood_obj = next((m for m in self.pack.index.moods if m.name == mood_name), None)
                if mood_obj:
                    captions = mood_obj.captions[:3]  # Sample up to 3 captions

            metadata.append({
                "name": mood_name,
                "image_count": len(mood_images),
                "video_count": len(mood_videos),
                "audio_count": len(mood_audio),
                "caption_sample": captions,
            })
        return metadata

    def get_state_summary(self) -> str:
        """Get a JSON-serializable summary of the current state for the AI."""
        return {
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
                "notificationChance": self.settings.notification_chance,
                "videoVolume": self.settings.video_volume,
                "audioVolume": self.settings.audio_volume,
                "delay_ms": self.settings.delay,
            },
        }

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

        # Temperature: raw float (0.0-2.0)
        temperature = self.settings.ai_temperature

        try:
            # Build request
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": self.settings.ai_max_tokens,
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
        # Try to extract JSON from the response
        content = content.strip()
        if not content.startswith("["):
            # Try to find JSON array in the text
            start = content.rfind("[")
            end = content.rfind("]") + 1
            if start != -1 and end != 0:
                content = content[start:end]

        try:
            actions = json.loads(content)
        except json.JSONDecodeError:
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

    def execute_actions(self, root, actions: list[AIAction]) -> None:
        """Execute a list of AI actions."""
        from features.audio import play_audio
        from features.corruption import update_corruption_level
        from features.misc import open_web, send_notification
        from os_utils import set_wallpaper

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
                        self.pack.active_moods = mood_set

                    case "enable_mood":
                        mood = action.params.get("mood")
                        if mood and mood in self.pack.allowed_moods:
                            self.pack.active_moods.add(mood)

                    case "disable_mood":
                        mood = action.params.get("mood")
                        if mood and mood in self.pack.active_moods:
                            self.pack.active_moods.remove(mood)

                    case "set_config":
                        # Adjust popup frequencies and settings on the fly
                        config_map = {
                            "popupMod": "image_chance",
                            "vidMod": "video_chance",
                            "audioMod": "audio_chance",
                            "promptMod": "prompt_chance",
                            "capPopChance": "subliminal_chance",
                            "notificationChance": "notification_chance",
                            "videoVolume": "video_volume",
                            "audioVolume": "audio_volume",
                        }
                        for key, attr in config_map.items():
                            if key in action.params:
                                setattr(self.settings, attr, action.params[key])
                                logging.info(f"AI set {key} = {action.params[key]}")

                    case "set_delay":
                        delay = action.params.get("delay_ms", 5000)
                        delay = max(2000, min(10000, delay))  # Clamp 2-10s
                        self.settings.ai_turn_delay = delay
                        logging.info(f"AI set delay = {delay}ms")

                    case "speak":
                        # TTS voiceline — placeholder for now
                        text = action.params.get("text", "hey~")
                        logging.info(f"AI speaks: {text}")

                    case "screenshot":
                        # Take screenshot — placeholder for now
                        logging.info("AI taking screenshot")

                    case "corrupt":
                        update_corruption_level(self.settings, self.pack, self.state)

                    case "close_popups":
                        for popup in self.state.popups.copy():
                            popup.close()

                    case "wait":
                        pass  # Do nothing

            except Exception as e:
                logging.warning(f"AI action '{action.action}' failed: {e}")

    def run_turn(self, root) -> None:
        """Run one AI turn: query the API and execute actions."""
        self.turn_count += 1
        # Run the AI call in a background thread to avoid blocking the UI
        from threading import Thread
        Thread(target=self._run_turn_thread, args=(root,), daemon=True).start()

    def _run_turn_thread(self, root) -> None:
        actions = self.call_ai()
        if actions:
            logging.info(f"AI turn {self.turn_count}: {len(actions)} actions")
            # Execute actions on the main thread
            root.after(0, lambda: self.execute_actions(root, actions))
