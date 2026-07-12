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
    action: str  # e.g. "image", "video", "audio", "prompt", "subliminal", "notification", "web", "set_mood", "close_popups", "set_wallpaper", "corrupt"
    params: dict[str, Any] = field(default_factory=dict)


DEFAULT_SYSTEM_PROMPT = """You are an AI controller for Edgeware++, a fetish popup program.
Your job is to control the experience by deciding what popups and actions to trigger.

Available actions (return as JSON array):
- {"action": "image", "params": {"filename": "image_name.jpg"}} - Open an image popup
- {"action": "video", "params": {"filename": "video_name.mp4"}} - Open a video popup
- {"action": "audio", "params": {"filename": "audio_name.mp3"}} - Play audio
- {"action": "prompt", "params": {"text": "Question or command for the user"}} - Show a prompt
- {"action": "subliminal", "params": {"text": "Hidden message"}} - Flash a subliminal
- {"action": "notification", "params": {"text": "Notification message"}} - Send notification
- {"action": "web", "params": {"url": "https://example.com"}} - Open a web page
- {"action": "set_mood", "params": {"moods": ["mood1", "mood2"]}} - Set active moods
- {"action": "enable_mood", "params": {"mood": "mood_name"}} - Enable a specific mood
- {"action": "disable_mood", "params": {"mood": "mood_name"}} - Disable a specific mood
- {"action": "close_popups", "params": {}} - Close all open popups
- {"action": "set_wallpaper", "params": {"filename": "wallpaper.jpg"}} - Change wallpaper
- {"action": "corrupt", "params": {}} - Advance corruption level
- {"action": "wait", "params": {}} - Do nothing this turn

Be creative, escalate gradually, and make the experience immersive.
Return ONLY a JSON array of actions, nothing else."""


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
            "available_images": self.available_images[:30],  # Limit to avoid token bloat
            "available_videos": self.available_videos[:30],
            "available_audio": self.available_audio[:30],
            "settings": {
                "image_chance": self.settings.image_chance,
                "video_chance": self.settings.video_chance,
                "audio_chance": self.settings.audio_chance,
                "prompt_chance": self.settings.prompt_chance,
                "subliminal_chance": self.settings.subliminal_chance,
                "notification_chance": self.settings.notification_chance,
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
        from features.image_popup import ImagePopup
        from features.misc import open_web, send_notification
        from features.prompt import Prompt
        from features.subliminal_popup import SubliminalPopup
        from features.video_popup import VideoPopup
        from os_utils import set_wallpaper
        from pathlib import Path

        def resource(dir: Path, filename: str | None) -> Path | None:
            return dir / filename if filename else None

        for action in actions:
            try:
                match action.action:
                    case "image":
                        filename = action.params.get("filename")
                        ImagePopup(root, self.settings, self.pack, self.state, resource(self.pack.paths.image, filename))

                    case "video":
                        filename = action.params.get("filename")
                        VideoPopup(root, self.settings, self.pack, self.state, resource(self.pack.paths.video, filename))

                    case "audio":
                        filename = action.params.get("filename")
                        play_audio(root, self.settings, self.pack, self.state, resource(self.pack.paths.audio, filename))

                    case "prompt":
                        text = action.params.get("text", "Submit~")
                        Prompt(self.settings, self.pack, self.state, text)

                    case "subliminal":
                        text = action.params.get("text", "mine")
                        SubliminalPopup(self.settings, self.pack, text)

                    case "notification":
                        text = action.params.get("text", "Hey~")
                        send_notification(self.settings, self.pack, text)

                    case "web":
                        url = action.params.get("url", "https://www.google.com")
                        open_web(self.pack, url)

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

                    case "close_popups":
                        for popup in self.state.popups.copy():
                            popup.close()

                    case "set_wallpaper":
                        filename = action.params.get("filename")
                        set_wallpaper(resource(self.pack.paths.root, filename))

                    case "corrupt":
                        update_corruption_level(self.settings, self.pack, self.state)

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
