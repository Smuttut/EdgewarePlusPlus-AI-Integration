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


import asyncio
import tkinter as tk
import edge_tts

from tkinter import (
    BooleanVar,
    Entry,
    Frame,
    Label,
    StringVar,
    Text,
)
import tkinter.ttk as ttk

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

        dynamic_toggle = ConfigToggle(ai_row, "Use Dynamic Corruption Floors", variable=vars.ai_dynamic_corruption)
        dynamic_toggle.grid(0, 1)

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

        # Forced view min interval (time cap)
        fv_interval_frame = Frame(fv_section)
        fv_interval_frame.pack(fill="x", pady=2)
        Label(fv_interval_frame, text="Min interval (seconds):").pack(side="left", padx=2)
        fv_interval_entry = Entry(fv_interval_frame, textvariable=vars.ai_forced_view_min_interval, width=8)
        fv_interval_entry.pack(side="left", padx=2)
        Label(fv_interval_frame, text="(default: 20, min seconds between forced view fires)").pack(side="left", padx=2)
        set_enabled_when(fv_interval_entry, enabled=(vars.ai_forced_view_enabled, True))

        # TTS section
        tts_section = ConfigSection(self.viewPort, "Text-to-Speech", "The AI can speak commentary via TTS. Uses Microsoft Edge TTS voices — free, no API key needed. Occasional voice lines when moods change, corruption shifts, or something notable happens. Forced TTS speaks every 8 turns as backup (immersive lines, no mood names).")
        tts_section.pack()

        tts_row = ConfigRow(tts_section)
        tts_row.pack()
        tts_toggle = ConfigToggle(tts_row, "Enable TTS Voice", variable=vars.ai_tts_enabled)
        tts_toggle.grid(0, 0)

        # Cum override buttons toggle
        override_toggle = ConfigToggle(tts_row, "Show Cum Override Buttons", variable=vars.ai_cum_override_enabled)
        override_toggle.grid(0, 1)

        # AI captions toggle
        captions_toggle = ConfigToggle(tts_row, "Enable AI Captions", variable=vars.ai_captions_enabled)
        captions_toggle.grid(0, 2)

        # Voice selector dropdown
        voices_data = []
        try:
            voices_data = asyncio.get_event_loop().run_until_complete(edge_tts.list_voices())
        except Exception:
            pass

        # Build master list: (display_label, voice_id)
        all_voice_labels = []
        for vid in sorted([v["ShortName"] for v in voices_data]) if voices_data else []:
            vd = next((v for v in voices_data if v["ShortName"] == vid), None)
            if vd:
                locale = vd.get("Locale", "")
                gender = vd.get("Gender", "")
                display = f"{locale} — {vid} ({gender})"
                all_voice_labels.append((display, vid))

        # Current voice from config
        current_voice = vars.ai_tts_voice.get() if vars.ai_tts_voice.get() else "en-US-AvaMultilingualNeural"

        # Show-all-languages toggle (default: English only)
        show_all_lang_var = BooleanVar(value=False)

        def filter_voices() -> list[tuple[str, str]]:
            if show_all_lang_var.get():
                return all_voice_labels
            return [(l, v) for l, v in all_voice_labels if v.startswith("en-")]

        def update_voice_list(*_: object) -> None:
            filtered = filter_voices()
            voice_combo.configure(values=[v[0] for v in filtered])
            # If current selection is no longer in filtered list, reset to first
            if voice_var.get() not in [v[0] for v in filtered]:
                if filtered:
                    voice_var.set(filtered[0][0])
                else:
                    voice_var.set("")

        # Dropdown frame
        voice_frame = Frame(tts_section)
        voice_frame.pack(fill="x", pady=2)
        Label(voice_frame, text="Voice:").pack(side="left", padx=2)

        initial_filtered = filter_voices()
        # Find matching label for current voice in initial (English-only) filter
        initial_label = None
        for label, vid in initial_filtered:
            if vid == current_voice:
                initial_label = label
                break
        if not initial_label:
            # Current voice not in English list — still show it
            initial_label = f"Default ({current_voice})"
            initial_filtered.insert(0, (initial_label, current_voice))

        voice_var = StringVar(value=initial_label)
        voice_combo = ttk.Combobox(voice_frame, values=[v[0] for v in initial_filtered], textvariable=voice_var, width=45, state="readonly")
        voice_combo.pack(side="left", padx=2)
        set_enabled_when(voice_combo, enabled=(vars.ai_tts_enabled, True))

        # Sync combobox selection back to vars.ai_tts_voice (store the actual voice ID, not the display label)
        def sync_voice(*_: object) -> None:
            chosen = voice_var.get()
            for label, vid in all_voice_labels:
                if label == chosen:
                    vars.ai_tts_voice.set(vid)
                    return
        voice_var.trace_add("write", sync_voice)

        # Wire filter toggle to update dropdown
        show_all_lang_var.trace_add("write", update_voice_list)

        # Test voice button
        def test_voice() -> None:
            # Get current voice ID
            chosen_label = voice_var.get()
            test_vid = None
            for label, vid in all_voice_labels:
                if label == chosen_label:
                    test_vid = vid
                    break
            if not test_vid:
                test_vid = current_voice

            test_btn.configure(state="disabled", text="Playing...")
            try:
                import os
                import tempfile
                import subprocess

                sample_text = "Hello gooner. Ready to get corrupted?"
                fd, tmp_path = tempfile.mkstemp(suffix=".mp3")
                os.close(fd)

                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    communicate = edge_tts.Communicate(sample_text, test_vid)
                    loop.run_until_complete(communicate.save(tmp_path))
                finally:
                    loop.close()

                proc = subprocess.Popen(
                    ["mpv", "--no-terminal", "--no-osc", tmp_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                proc.wait()

                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            except Exception as e:
                from tkinter import messagebox
                messagebox.showerror("TTS Test Failed", f"Could not play test voice:\n{e}")
            finally:
                test_btn.configure(state="normal", text="Test Voice")

        test_btn = tk.Button(voice_frame, text="Test Voice", command=test_voice)
        test_btn.pack(side="left", padx=2)
        set_enabled_when(test_btn, enabled=(vars.ai_tts_enabled, True))

        # "Show all languages" checkbox below the dropdown
        show_all_frame = Frame(tts_section)
        show_all_frame.pack(fill="x", pady=2)
        show_all_check = tk.Checkbutton(show_all_frame, text="Show all languages", variable=show_all_lang_var)
        show_all_check.pack(side="left", padx=2)

        # TTS frequency
        tts_freq_frame = Frame(tts_section)
        tts_freq_frame.pack(fill="x", pady=2)
        Label(tts_freq_frame, text="Forced TTS frequency (turns):").pack(side="left", padx=2)
        tts_freq_entry = Entry(tts_freq_frame, textvariable=vars.ai_forced_tts_frequency, width=8)
        tts_freq_entry.pack(side="left", padx=2)
        Label(tts_freq_frame, text="(default: 8, turns between forced TTS checks)").pack(side="left", padx=2)
        set_enabled_when(tts_freq_entry, enabled=(vars.ai_tts_enabled, True))

        # TTS min interval (time cap)
        tts_interval_frame = Frame(tts_section)
        tts_interval_frame.pack(fill="x", pady=2)
        Label(tts_interval_frame, text="Min interval (seconds):").pack(side="left", padx=2)
        tts_interval_entry = Entry(tts_interval_frame, textvariable=vars.ai_forced_tts_min_interval, width=8)
        tts_interval_entry.pack(side="left", padx=2)
        Label(tts_interval_frame, text="(default: 15, min seconds between forced TTS fires)").pack(side="left", padx=2)
        set_enabled_when(tts_interval_entry, enabled=(vars.ai_tts_enabled, True))

        # Character Personality section
        char_section = ConfigSection(self.viewPort, "Character Personality", "Choose a character card to shape the AI's personality and tone. Character cards are SillyTavern-compatible (PNG or JSON). Cards are loaded from the global characters directory and persist across packs. Voice is NOT auto-controlled by cards — TTS voice remains independent. Character is locked at session start; no mid-session switching.")
        char_section.pack()

        # Character card selector
        from character_cards import scan_character_directory
        from paths import Data

        char_dir = Data.CHARACTERS
        if not char_dir.is_dir():
            char_dir.mkdir(parents=True, exist_ok=True)

        # Build card list for dropdown
        cards = scan_character_directory(char_dir)
        card_names = ["default"]
        card_descriptions = {"default": "Default AI controller — playful, teasing, direct"}
        for c in cards:
            card_names.append(c.name)
            card_descriptions[c.name] = c.description[:80] + ("..." if len(c.description) > 80 else "") if c.description else c.name

        # Create a StringVar-backed dropdown for character selection
        from tkinter import OptionMenu
        char_var = StringVar(value=vars.ai_character_card.get() if vars.ai_character_card.get() in card_names else "default")
        char_dropdown_frame = Frame(char_section)
        char_dropdown_frame.pack(fill="x", pady=2)
        Label(char_dropdown_frame, text="Character Card:").pack(side="left", padx=2)
        char_dropdown = OptionMenu(char_dropdown_frame, char_var, *card_names)
        char_dropdown.configure(width=25)
        char_dropdown.pack(side="left", padx=2)
        set_enabled_when(char_dropdown, enabled=(vars.ai_enabled, True))

        # Sync dropdown back to vars
        def sync_char_card(*_: object) -> None:
            vars.ai_character_card.set(char_var.get())
        char_var.trace_add("write", sync_char_card)

        # Card preview label
        char_preview_frame = Frame(char_section)
        char_preview_frame.pack(fill="x", pady=2)
        char_preview_label = Label(char_preview_frame, text=card_descriptions.get(char_var.get(), ""), fg="gray", wraplength=600)
        char_preview_label.pack(side="left", padx=2)

        # Update preview on card change
        def update_char_preview(*_: object) -> None:
            name = char_var.get()
            desc = card_descriptions.get(name, "")
            char_preview_label.configure(text=desc)
        char_var.trace_add("write", update_char_preview)

        # User description
        user_desc_frame = Frame(char_section)
        user_desc_frame.pack(fill="x", pady=2)
        Label(user_desc_frame, text="About you (optional):").pack(side="left", padx=2)
        user_desc_text = Text(user_desc_frame, height=3, width=40)
        user_desc_text.pack(side="left", padx=2, fill="both", expand=True)
        user_desc_text.insert("1.0", vars.ai_user_description.get())
        set_enabled_when(user_desc_text, enabled=(vars.ai_enabled, True))

        def sync_user_desc() -> None:
            vars.ai_user_description.set(user_desc_text.get("1.0", "end-1c").strip())
        user_desc_text.bind("<KeyRelease>", lambda _: sync_user_desc())

        # User Descriptors section (for TTS personalization)
        desc_section = ConfigSection(self.viewPort, "TTS Personalization", "Physical descriptors and nicknames that may be randomly injected into forced TTS prompts. Each descriptor has a ~33% chance of appearing per TTS generation. Leave as 'Not set' to skip that descriptor entirely.")
        desc_section.pack()

        # Descriptor dropdowns
        desc_row = ConfigRow(desc_section)
        desc_row.pack()

        sex_options = ["not_set", "boy", "girl"]
        cock_options = ["not_set", "small", "medium", "large"]
        testicle_options = ["not_set", "small", "medium", "large"]
        breast_options = ["not_set", "none", "small", "perky", "large", "massive"]

        sex_var = StringVar(value=vars.user_sex.get() if vars.user_sex.get() else "not_set")
        cock_var = StringVar(value=vars.user_cock_size.get() if vars.user_cock_size.get() else "not_set")
        testicle_var = StringVar(value=vars.user_testicle_size.get() if vars.user_testicle_size.get() else "not_set")
        breast_var = StringVar(value=vars.user_breast_size.get() if vars.user_breast_size.get() else "not_set")

        def make_dropdown(parent: Frame, label: str, options: list, var: StringVar, setting_var: StringVar, row: int, col: int) -> None:
            lbl = Label(parent, text=label, width=14, anchor="w")
            lbl.grid(row=row, column=col, padx=2, pady=2, sticky="w")
            dropdown = ttk.Combobox(parent, values=options, textvariable=var, width=12, state="readonly")
            dropdown.grid(row=row, column=col+1, padx=2, pady=2, sticky="w")
            def sync(*_: object) -> None:
                setting_var.set(var.get())
            dropdown.bind("<<ComboboxSelected>>", sync)

        make_dropdown(desc_row, "Sex:", sex_options, sex_var, vars.user_sex, 0, 0)
        make_dropdown(desc_row, "Cock size:", cock_options, cock_var, vars.user_cock_size, 0, 2)
        make_dropdown(desc_row, "Testicle size:", testicle_options, testicle_var, vars.user_testicle_size, 1, 0)
        make_dropdown(desc_row, "Breast size:", breast_options, breast_var, vars.user_breast_size, 1, 2)

        # Enable/disable descriptors based on AI enabled
        for child in desc_row.grid_slaves():
            set_enabled_when(child, enabled=(vars.ai_enabled, True))

        # Nicknames field
        nick_frame = Frame(desc_section)
        nick_frame.pack(fill="x", pady=2)
        Label(nick_frame, text="Nicknames (comma-separated):").pack(side="left", padx=2)
        nick_text = Entry(nick_frame, width=50)
        nick_text.pack(side="left", padx=2, fill="x", expand=True)
        nick_text.insert(0, vars.user_nicknames.get())
        set_enabled_when(nick_text, enabled=(vars.ai_enabled, True))

        def sync_nicknames() -> None:
            vars.user_nicknames.set(nick_text.get().strip())
        nick_text.bind("<KeyRelease>", lambda _: sync_nicknames())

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
