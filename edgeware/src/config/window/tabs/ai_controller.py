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


from tkinter import (
    Entry,
    Frame,
    Label,
    Text,
)

from config.vars import Vars
from config.window.widgets.layout import ConfigRow, ConfigSection, ConfigToggle, set_enabled_when
from config.window.widgets.scroll_frame import ScrollFrame


INTRO_TEXT = "Let an AI control Edgeware++! Connect to any OpenAI-compatible API endpoint (Ollama, LM Studio, vLLM, etc.) and let the AI decide what popups to show, what moods to set, and how to control your experience~\n\nThe AI gets the current state (popup count, available media, active moods, settings) and returns actions to perform. Make sure your API endpoint is running before enabling this!"


class AIControllerTab(ScrollFrame):
    def __init__(self, vars: Vars) -> None:
        super().__init__()

        # AI Controller section
        ai_section = ConfigSection(self.viewPort, "AI Controller", INTRO_TEXT)
        ai_section.pack()

        ai_row = ConfigRow(ai_section)
        ai_row.pack()

        ai_toggle = ConfigToggle(ai_row, "Enable AI Controller", variable=vars.ai_enabled)
        ai_toggle.grid(0, 0)

        # Connection settings
        connection_section = ConfigSection(self.viewPort, "Connection", "Configure your AI API endpoint.")
        connection_section.pack()

        # API URL
        url_frame = Frame(connection_section)
        url_frame.pack(fill="x", pady=2)
        Label(url_frame, text="API URL:").pack(side="left", padx=2)
        url_entry = Entry(url_frame, textvariable=vars.ai_api_url, width=50)
        url_entry.pack(side="left", padx=2)
        set_enabled_when(url_entry, enabled=(vars.ai_enabled, True))

        # API Key
        key_frame = Frame(connection_section)
        key_frame.pack(fill="x", pady=2)
        Label(key_frame, text="API Key:").pack(side="left", padx=2)
        key_entry = Entry(key_frame, textvariable=vars.ai_api_key, width=30)
        key_entry.pack(side="left", padx=2)
        Label(key_frame, text="(leave empty if not needed)").pack(side="left", padx=2)
        set_enabled_when(key_entry, enabled=(vars.ai_enabled, True))

        # Model
        model_frame = Frame(connection_section)
        model_frame.pack(fill="x", pady=2)
        Label(model_frame, text="Model:").pack(side="left", padx=2)
        model_entry = Entry(model_frame, textvariable=vars.ai_model, width=30)
        model_entry.pack(side="left", padx=2)
        Label(model_frame, text="(e.g. qwen3-8b, llama3, mistral)").pack(side="left", padx=2)
        set_enabled_when(model_entry, enabled=(vars.ai_enabled, True))

        # Behavior settings
        behavior_section = ConfigSection(self.viewPort, "Behavior", "Tune how the AI behaves.")
        behavior_section.pack()

        # Temperature
        temp_frame = Frame(behavior_section)
        temp_frame.pack(fill="x", pady=2)
        Label(temp_frame, text="Temperature (0.0-2.0):").pack(side="left", padx=2)
        temp_entry = Entry(temp_frame, textvariable=vars.ai_temperature, width=8)
        temp_entry.pack(side="left", padx=2)
        Label(temp_frame, text="(higher = more creative/random)").pack(side="left", padx=2)
        set_enabled_when(temp_entry, enabled=(vars.ai_enabled, True))

        # Max tokens
        tokens_frame = Frame(behavior_section)
        tokens_frame.pack(fill="x", pady=2)
        Label(tokens_frame, text="Max tokens:").pack(side="left", padx=2)
        tokens_entry = Entry(tokens_frame, textvariable=vars.ai_max_tokens, width=8)
        tokens_entry.pack(side="left", padx=2)
        Label(tokens_frame, text="(response length limit)").pack(side="left", padx=2)
        set_enabled_when(tokens_entry, enabled=(vars.ai_enabled, True))

        # Max actions
        actions_frame = Frame(behavior_section)
        actions_frame.pack(fill="x", pady=2)
        Label(actions_frame, text="Max actions per turn:").pack(side="left", padx=2)
        actions_entry = Entry(actions_frame, textvariable=vars.ai_max_actions, width=8)
        actions_entry.pack(side="left", padx=2)
        Label(actions_frame, text="(how many actions the AI can trigger per turn)").pack(side="left", padx=2)
        set_enabled_when(actions_entry, enabled=(vars.ai_enabled, True))

        # Turn delay
        delay_frame = Frame(behavior_section)
        delay_frame.pack(fill="x", pady=2)
        Label(delay_frame, text="Turn delay (ms):").pack(side="left", padx=2)
        delay_entry = Entry(delay_frame, textvariable=vars.ai_turn_delay, width=8)
        delay_entry.pack(side="left", padx=2)
        Label(delay_frame, text="(time between AI turns, also controls popup delay)").pack(side="left", padx=2)
        set_enabled_when(delay_entry, enabled=(vars.ai_enabled, True))

        # Vision Analysis section
        vision_section = ConfigSection(self.viewPort, "Vision Analysis", "Let the AI see what's happening. Analyzes displayed images for mood classification and screen awareness for reactive commentary. Requires a vision-capable model (e.g. qwen3, llama3.2, gpt-4o). Runs asynchronously — does not block popups.")
        vision_section.pack()

        # Vision toggle
        vision_row = ConfigRow(vision_section)
        vision_row.pack()
        vision_toggle = ConfigToggle(vision_row, "Enable Vision Analysis", variable=vars.ai_vision_enabled)
        vision_toggle.grid(0, 0)

        # Vision frequency
        vision_freq_frame = Frame(vision_section)
        vision_freq_frame.pack(fill="x", pady=2)
        Label(vision_freq_frame, text="Live analysis frequency (turns):").pack(side="left", padx=2)
        vision_freq_entry = Entry(vision_freq_frame, textvariable=vars.ai_vision_frequency, width=8)
        vision_freq_entry.pack(side="left", padx=2)
        Label(vision_freq_frame, text="(analyze current image every N turns, default: 5)").pack(side="left", padx=2)
        set_enabled_when(vision_freq_entry, enabled=(vars.ai_vision_enabled, True))

        # Pre-analysis toggle
        pre_row = ConfigRow(vision_section)
        pre_row.pack()
        pre_toggle = ConfigToggle(pre_row, "Pre-analysis at startup", variable=vars.ai_vision_pre_analysis)
        pre_toggle.grid(0, 0)

        # Pre-analysis samples
        samples_frame = Frame(vision_section)
        samples_frame.pack(fill="x", pady=2)
        Label(samples_frame, text="Pre-analysis samples per mood:").pack(side="left", padx=2)
        samples_entry = Entry(samples_frame, textvariable=vars.ai_vision_samples, width=8)
        samples_entry.pack(side="left", padx=2)
        Label(samples_frame, text="(analyze N sample images per mood at startup, default: 2)").pack(side="left", padx=2)
        set_enabled_when(samples_entry, enabled=(vars.ai_vision_pre_analysis, True))

        # Screen Awareness section
        screen_section = ConfigSection(self.viewPort, "Screen Awareness", "The AI takes periodic screenshots of your desktop to see what's happening. Can detect if you're ignoring popups and reactively crank up intensity as a playful tease.")
        screen_section.pack()

        # Screen awareness toggle
        screen_row = ConfigRow(screen_section)
        screen_row.pack()
        screen_toggle = ConfigToggle(screen_row, "Enable Screen Awareness", variable=vars.ai_screen_awareness)
        screen_toggle.grid(0, 0)

        # Screen frequency
        screen_freq_frame = Frame(screen_section)
        screen_freq_frame.pack(fill="x", pady=2)
        Label(screen_freq_frame, text="Screen check frequency (turns):").pack(side="left", padx=2)
        screen_freq_entry = Entry(screen_freq_frame, textvariable=vars.ai_screen_frequency, width=8)
        screen_freq_entry.pack(side="left", padx=2)
        Label(screen_freq_frame, text="(take screenshot every N turns, default: 10)").pack(side="left", padx=2)
        set_enabled_when(screen_freq_entry, enabled=(vars.ai_screen_awareness, True))

        # TTS section
        tts_section = ConfigSection(self.viewPort, "Text-to-Speech", "The AI can speak commentary via TTS. Uses Microsoft Edge TTS voices — free, no API key needed. Occasional voice lines when moods change, corruption shifts, or something notable happens.")
        tts_section.pack()

        tts_row = ConfigRow(tts_section)
        tts_row.pack()
        tts_toggle = ConfigToggle(tts_row, "Enable TTS Voice", variable=vars.ai_tts_enabled)
        tts_toggle.grid(0, 0)

        # System prompt
        prompt_section = ConfigSection(self.viewPort, "System Prompt", "Customize the AI's system prompt. Leave empty for the default (recommended). The AI receives the current state and returns a JSON array of actions.")
        prompt_section.pack()

        prompt_text = Text(prompt_section, height=8, width=60)
        prompt_text.pack(fill="both", expand=1, padx=5, pady=5)
        prompt_text.insert("1.0", vars.ai_system_prompt.get())
        set_enabled_when(prompt_text, enabled=(vars.ai_enabled, True))

        # Sync text widget with var
        def sync_prompt() -> None:
            vars.ai_system_prompt.set(prompt_text.get("1.0", "end-1c").strip())

        prompt_text.bind("<KeyRelease>", lambda _: sync_prompt())

        # Available actions reference
        actions_ref = ConfigSection(self.viewPort, "Available AI Actions",
            'The AI can trigger these actions: image, video, audio, prompt, subliminal, notification, web, set_mood, enable_mood, disable_mood, close_popups, set_wallpaper, corrupt, wait.')
        actions_ref.pack()
