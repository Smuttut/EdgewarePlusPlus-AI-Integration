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


INTRO_TEXT = "Let an AI control Edgeware++! Connect to any OpenAI-compatible API endpoint (Ollama, LM Studio, vLLM, etc.) and let the AI decide what popups to show, what moods to set, and how to control your experience~\n\nThe AI gets the current state (popup count, available media, active moods, settings, user behavior) and returns actions to perform. Make sure your API endpoint is running before enabling this!"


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

        # Forced View section
        fv_section = ConfigSection(self.viewPort, "Forced View", "The AI picks a random image from the active mood, analyzes it with vision, and spawns an oversized popup (40-70% screen) with no close button. It speaks a teasing TTS line about the image. The popup auto-destroys after a set duration. Forces the user to admire a specific image~")
        fv_section.pack()

        fv_row = ConfigRow(fv_section)
        fv_row.pack()
        fv_toggle = ConfigToggle(fv_row, "Enable Forced View", variable=vars.ai_forced_view_enabled)
        fv_toggle.grid(0, 0)

        fv_freq_frame = Frame(fv_section)
        fv_freq_frame.pack(fill="x", pady=2)
        Label(fv_freq_frame, text="Frequency (turns between forced views):").pack(side="left", padx=2)
        fv_freq_entry = Entry(fv_freq_frame, textvariable=vars.ai_forced_view_frequency, width=8)
        fv_freq_entry.pack(side="left", padx=2)
        Label(fv_freq_frame, text="(default: 10)").pack(side="left", padx=2)
        set_enabled_when(fv_freq_entry, enabled=(vars.ai_forced_view_enabled, True))

        fv_dur_frame = Frame(fv_section)
        fv_dur_frame.pack(fill="x", pady=2)
        Label(fv_dur_frame, text="Duration (seconds popup stays):").pack(side="left", padx=2)
        fv_dur_entry = Entry(fv_dur_frame, textvariable=vars.ai_forced_view_duration, width=8)
        fv_dur_entry.pack(side="left", padx=2)
        Label(fv_dur_frame, text="(default: 30)").pack(side="left", padx=2)
        set_enabled_when(fv_dur_entry, enabled=(vars.ai_forced_view_enabled, True))

        fv_min_frame = Frame(fv_section)
        fv_min_frame.pack(fill="x", pady=2)
        Label(fv_min_frame, text="Min size (% of screen):").pack(side="left", padx=2)
        fv_min_entry = Entry(fv_min_frame, textvariable=vars.ai_forced_view_min_size, width=8)
        fv_min_entry.pack(side="left", padx=2)
        Label(fv_min_frame, text="(default: 40)").pack(side="left", padx=2)
        set_enabled_when(fv_min_entry, enabled=(vars.ai_forced_view_enabled, True))

        fv_max_frame = Frame(fv_section)
        fv_max_frame.pack(fill="x", pady=2)
        Label(fv_max_frame, text="Max size (% of screen):").pack(side="left", padx=2)
        fv_max_entry = Entry(fv_max_frame, textvariable=vars.ai_forced_view_max_size, width=8)
        fv_max_entry.pack(side="left", padx=2)
        Label(fv_max_frame, text="(default: 70)").pack(side="left", padx=2)
        set_enabled_when(fv_max_entry, enabled=(vars.ai_forced_view_enabled, True))

        # TTS section
        tts_section = ConfigSection(self.viewPort, "Text-to-Speech", "The AI can speak commentary via TTS. Uses Microsoft Edge TTS voices — free, no API key needed. Occasional voice lines when moods change, corruption shifts, or something notable happens. Forced TTS speaks every 8 turns as backup (immersive lines, no mood names).")
        tts_section.pack()

        tts_row = ConfigRow(tts_section)
        tts_row.pack()
        tts_toggle = ConfigToggle(tts_row, "Enable TTS Voice", variable=vars.ai_tts_enabled)
        tts_toggle.grid(0, 0)

        # Corruption Bar section
        bar_section = ConfigSection(self.viewPort, "Corruption Bar (Visual Feedback)", "A floating, borderless bar at the top-center showing corruption level, XP progress, and color gradient. Fades out when idle, reappears on corruption changes.")
        bar_section.pack()

        bar_row = ConfigRow(bar_section)
        bar_row.pack()
        bar_toggle = ConfigToggle(bar_row, "Show Corruption Bar", variable=vars.ai_corruption_bar)
        bar_toggle.grid(0, 0)

        # XP System Info
        xp_section = ConfigSection(self.viewPort, "XP System (Auto-Advance Corruption)",
            "Corruption advances automatically based on XP accumulation:\n\n"
            "XP Sources:\n"
            "  • Time: +0.5 XP per turn (slower leveling)\n"
            "  • Spam closing: +3 XP per burst (fighting back!)\n"
            "  • Leaving popups open: +2 XP per burst (accepting it!)\n"
            "  • Idle 60+ seconds: +2 XP (zoning out!)\n"
            "  • Mood changes: +1 XP (shifting things up)\n\n"
            "Level Thresholds:\n"
            "  L1→L2: 25 XP  |  L2→L3: 35 XP  |  L3→L4: 45 XP\n"
            "  L4→L5: 55 XP  |  L5→L6: 65 XP  |  L6→L7: 75 XP\n"
            "  L7→L8: 85 XP  |  L8→L9: 95 XP  |  L9→L10: 105 XP\n"
            "  L10→L11: 110 XP  |  L11→L12: 120 XP\n\n"
            "AI can de-corrupt strategically (Level 8 tease phase).")
        xp_section.pack()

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

        # Corruption levels reference
        levels_ref = ConfigSection(self.viewPort, "Corruption Levels (1-12)",
            "12 levels mimicking the Addi pack arc:\n"
            "L1: Lazy start (30% images, 12s delay)\n"
            "L2: More images (50%, 10s)\n"
            "L3: Video + audio enters (70%, 8s)\n"
            "L4: Steady (80%, 6s)\n"
            "L5: Goth theme, hypno begins (85%, 5s)\n"
            "L6: Full popup flood (90%, 4s)\n"
            "L7: Heavy goon mode (95%, 3s)\n"
            "L8: CLEAR SCREEN tease — denial enters (20%, 5s)\n"
            "L9: Burst back in (95%, 2.5s)\n"
            "L10: Near-max everything (100%, 1.5s)\n"
            "L11: Buttonless + timeouts (100%, 1s)\n"
            "L12: Full chaos, panic disabled (100%, 0.75s)\n\n"
            "Denial: 0% for L1-7, 10%+ for L8+. Hypno: 0% for L1-7, 5-10% for L8-12.")
        levels_ref.pack()

        # Behavior tracking reference
        behavior_ref = ConfigSection(self.viewPort, "User Behavior Tracking",
            "The AI tracks your popup behavior to decide corruption:\n"
            "- Spam-closing popups → advances corruption (you're fighting back!)\n"
            "- Leaving popups open → advances corruption (you're accepting it!)\n"
            "- Idling for 60+ seconds → advances corruption (you're zoning out!)\n"
            "- Normal behavior → steady or slow progression\n\n"
            "Burst actions:\n"
            "- start_denial_burst: 100% denial for ~2 minutes (L8+)\n"
            "- start_hypno_burst: 100% hypno for ~2 minutes (L8+)\n"
            "- start_buttonless_burst: No close buttons for ~90 seconds")
        behavior_ref.pack()

        # Available actions reference
        actions_ref = ConfigSection(self.viewPort, "Available AI Actions",
            "set_config (adjust dials), set_mood, enable_mood, disable_mood, set_delay, speak (TTS), forced_view, corrupt, de_corrupt, close_popups, wait.\\n"
            "Burst: start_denial_burst, start_hypno_burst, start_buttonless_burst.\\n"
            "Content: spawn_prompt (1-3%), set_caption (10 turns).\\n"
            "Config keys: popupMod, vidMod, audioMod, promptMod (1-3%), capPopChance, denialChance, hypnoChance, notificationChance, videoVolume, audioVolume, buttonless, timeoutPopups, panicDisabled.")
        actions_ref.pack()
