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
import os
import tkinter as tk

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
from config.window.widgets.layout import ConfigMessage, ConfigRow, ConfigScale, ConfigSection, ConfigToggle, set_enabled_when
from config.window.widgets.scroll_frame import ScrollFrame
from config.window.widgets.tooltip import CreateToolTip


INTRO_TEXT = "Let an AI control Edgeware++! Connect to any OpenAI-compatible API endpoint (Ollama, LM Studio, vLLM, etc.) and let the AI decide what popups to show, what moods to set, and how to control your experience~"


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

        # Corruption Floors section — our dynamic corruption system toggle,
        # isolated from the main AI section so the hint clearly refers to it.
        floors_section = ConfigSection(
            self.viewPort,
            "Corruption Floors",
            "When checked, the AI generates its own corruption floors — level pacing, media chances, "
            "and per-level settings — all configurable in the AI Corruption tab. When unchecked, the "
            "pack's own corruption.json drives the levels instead (requires Corruption Mode enabled in "
            "the Corruption tab).",
        )
        floors_section.pack()

        floors_row = ConfigRow(floors_section)
        floors_row.pack()

        dynamic_toggle = ConfigToggle(floors_row, "Use Dynamic Corruption Floors", variable=vars.ai_dynamic_corruption)
        dynamic_toggle.grid(0, 0)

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
        set_enabled_when(key_entry, enabled=(vars.ai_enabled, True))
        ConfigMessage(connection_section, "(leave empty if not needed)").pack()

        # Model
        model_frame = Frame(connection_section)
        model_frame.pack(fill="x", pady=2)
        Label(model_frame, text="Model:").pack(side="left", padx=2)
        model_entry = Entry(model_frame, textvariable=vars.ai_model, width=30)
        model_entry.pack(side="left", padx=2)
        set_enabled_when(model_entry, enabled=(vars.ai_enabled, True))
        ConfigMessage(connection_section, "(e.g. qwen3-8b, llama3, mistral)").pack()

        # Behavior settings
        behavior_section = ConfigSection(self.viewPort, "Behavior", "Tune how the AI behaves.")
        behavior_section.pack()

        # Temperature
        temp_frame = Frame(behavior_section)
        temp_frame.pack(fill="x", pady=2)
        Label(temp_frame, text="Temperature (0.0-2.0):").pack(side="left", padx=2)
        temp_entry = Entry(temp_frame, textvariable=vars.ai_temperature, width=8)
        temp_entry.pack(side="left", padx=2)
        set_enabled_when(temp_entry, enabled=(vars.ai_enabled, True))
        ConfigMessage(behavior_section, "(higher = more creative/random)").pack()

        # Vision Analysis section
        vision_section = ConfigSection(self.viewPort, "Vision Analysis", "Let the AI analyze images for mood classification. Requires a vision-capable model (e.g. qwen3, gemma4).")
        vision_section.pack()

        # Vision toggle
        vision_row = ConfigRow(vision_section)
        vision_row.pack()
        vision_toggle = ConfigToggle(vision_row, "Enable Vision Analysis", variable=vars.ai_vision_enabled)
        vision_toggle.grid(0, 0)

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
        set_enabled_when(samples_entry, enabled=(vars.ai_vision_pre_analysis, True))
        ConfigMessage(vision_section, "(analyze N sample images per mood at startup, default: 2)").pack()

        # Mood theme analysis toggle
        theme_row = ConfigRow(vision_section)
        theme_row.pack()
        theme_toggle = ConfigToggle(theme_row, "Mood Theme Analysis", variable=vars.ai_vision_mood_themes)
        theme_toggle.grid(0, 0)
        ConfigMessage(vision_section, "(after pre-analysis, the AI writes a short \"theme\" for each mood and uses it in voice lines, captions, and forced view — e.g. teasing that you're jerking off to cartoons instead of real women)").pack()

        # Media impact toggle
        media_row = ConfigRow(vision_section)
        media_row.pack()
        media_toggle = ConfigToggle(media_row, "Media impact on mood intensity", variable=vars.ai_vision_media_impact)
        media_toggle.grid(0, 0)
        ConfigMessage(vision_section, "(video/audio/caption counts nudge a mood's classified intensity — off = the AI content classification is the sole driver)").pack()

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
        set_enabled_when(fv_freq_entry, enabled=(vars.ai_forced_view_enabled, True))
        ConfigMessage(fv_section, "(default: 10)").pack()

        fv_dur_frame = Frame(fv_section)
        fv_dur_frame.pack(fill="x", pady=2)
        Label(fv_dur_frame, text="Duration (seconds popup stays):").pack(side="left", padx=2)
        fv_dur_entry = Entry(fv_dur_frame, textvariable=vars.ai_forced_view_duration, width=8)
        fv_dur_entry.pack(side="left", padx=2)
        set_enabled_when(fv_dur_entry, enabled=(vars.ai_forced_view_enabled, True))
        ConfigMessage(fv_section, "(default: 30)").pack()

        fv_min_frame = Frame(fv_section)
        fv_min_frame.pack(fill="x", pady=2)
        Label(fv_min_frame, text="Min size (% of screen):").pack(side="left", padx=2)
        fv_min_entry = Entry(fv_min_frame, textvariable=vars.ai_forced_view_min_size, width=8)
        fv_min_entry.pack(side="left", padx=2)
        set_enabled_when(fv_min_entry, enabled=(vars.ai_forced_view_enabled, True))
        ConfigMessage(fv_section, "(default: 40)").pack()

        fv_max_frame = Frame(fv_section)
        fv_max_frame.pack(fill="x", pady=2)
        Label(fv_max_frame, text="Max size (% of screen):").pack(side="left", padx=2)
        fv_max_entry = Entry(fv_max_frame, textvariable=vars.ai_forced_view_max_size, width=8)
        fv_max_entry.pack(side="left", padx=2)
        set_enabled_when(fv_max_entry, enabled=(vars.ai_forced_view_enabled, True))
        ConfigMessage(fv_section, "(default: 70)").pack()

        # Forced view min interval (time cap)
        fv_interval_frame = Frame(fv_section)
        fv_interval_frame.pack(fill="x", pady=2)
        Label(fv_interval_frame, text="Min interval (seconds):").pack(side="left", padx=2)
        fv_interval_entry = Entry(fv_interval_frame, textvariable=vars.ai_forced_view_min_interval, width=8)
        fv_interval_entry.pack(side="left", padx=2)
        set_enabled_when(fv_interval_entry, enabled=(vars.ai_forced_view_enabled, True))
        ConfigMessage(fv_section, "(default: 20, min seconds between forced view fires)").pack()

        # ── TTS section ──
        tts_section = ConfigSection(
            self.viewPort,
            "Text-to-Speech",
            "The AI can speak commentary via TTS. Choose one engine: Edge TTS (free, online, Microsoft voices) "
            "or Pocket-TTS (local, offline, voice cloning). Only one engine can be active at a time~",
        )
        tts_section.pack()

        # Master TTS toggle row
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

        # Engine selection row
        engine_row = ConfigRow(tts_section)
        engine_row.pack()
        pocket_toggle = ConfigToggle(engine_row, "Pocket-TTS (Local, Voice Cloning)", variable=vars.ai_pocket_tts_enabled)
        pocket_toggle.grid(0, 0)
        edge_toggle = ConfigToggle(engine_row, "Edge TTS (Online, Microsoft Voices)", variable=vars.ai_edge_tts_enabled)
        edge_toggle.grid(0, 1)

        # ── Mutual exclusivity: disabling one engine when the other is checked ──
        def on_edge_toggled(*_: object) -> None:
            if vars.ai_edge_tts_enabled.get():
                vars.ai_pocket_tts_enabled.set(False)

        def on_pocket_toggled(*_: object) -> None:
            if vars.ai_pocket_tts_enabled.get():
                vars.ai_edge_tts_enabled.set(False)

        vars.ai_edge_tts_enabled.trace_add("write", on_edge_toggled)
        vars.ai_pocket_tts_enabled.trace_add("write", on_pocket_toggled)

        # ── TTS playback volume (shared by both engines, 0-200%) ──
        tts_vol_frame = Frame(tts_section)
        tts_vol_frame.pack(fill="x", padx=(10, 0), pady=(4, 0))
        Label(tts_vol_frame, text="── TTS Playback ──", font=("", -1, "bold")).pack(anchor="w", pady=2)
        tts_volume = ConfigScale(tts_vol_frame, "TTS Volume (% — both engines, above 100% amplifies)", variable=vars.ai_tts_volume, from_=0, to=200, enabled=(vars.ai_tts_enabled, True))
        tts_volume.pack()

        # ── EDGE TTS sub-section ──
        edge_frame = Frame(tts_section)
        edge_frame.pack(fill="x", padx=(10, 0), pady=(4, 0))
        Label(edge_frame, text="── Edge TTS ──", font=("", -1, "bold")).pack(anchor="w", pady=2)

        # Edge TTS: voice dropdown
        voices_data = []
        try:
            import edge_tts  # lazy: optional dep — missing package just means no voice list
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
            if voice_var.get() not in [v[0] for v in filtered]:
                if filtered:
                    voice_var.set(filtered[0][0])
                else:
                    voice_var.set("")

        initial_filtered = filter_voices()
        initial_label = None
        for label, vid in initial_filtered:
            if vid == current_voice:
                initial_label = label
                break
        if not initial_label:
            initial_label = f"Default ({current_voice})"
            initial_filtered.insert(0, (initial_label, current_voice))

        voice_var = StringVar(value=initial_label)
        voice_frame = Frame(edge_frame)
        voice_frame.pack(fill="x", pady=2)
        Label(voice_frame, text="Voice:").pack(side="left", padx=2)
        voice_combo = ttk.Combobox(
            voice_frame, values=[v[0] for v in initial_filtered], textvariable=voice_var, width=45, state="readonly"
        )
        voice_combo.pack(side="left", padx=2)

        def sync_voice(*_: object) -> None:
            chosen = voice_var.get()
            for label, vid in all_voice_labels:
                if label == chosen:
                    vars.ai_tts_voice.set(vid)
                    return

        voice_var.trace_add("write", sync_voice)
        show_all_lang_var.trace_add("write", update_voice_list)

        # "Show all languages" checkbox
        show_all_frame = Frame(edge_frame)
        show_all_frame.pack(fill="x", pady=2)
        show_all_check = tk.Checkbutton(show_all_frame, text="Show all languages", variable=show_all_lang_var)
        show_all_check.pack(side="left", padx=2)

        # Edge TTS test button
        def test_edge_voice() -> None:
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
                import edge_tts  # lazy: optional dep — a missing package shouldn't kill the test button

                sample_text = "Hello gooner. Ready to get corrupted?"
                fd, tmp_path = tempfile.mkstemp(suffix=".mp3")
                os.close(fd)

                try:
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    try:
                        communicate = edge_tts.Communicate(sample_text, test_vid)
                        loop.run_until_complete(communicate.save(tmp_path))
                    finally:
                        loop.close()
                except Exception as e:
                    from tkinter import messagebox
                    messagebox.showerror("Edge TTS Test Failed", f"Synthesis failed:\n{e}")
                    return

                from audio_playback import play_audio_file, describe_playback_failure

                played = play_audio_file(tmp_path, volume=vars.ai_tts_volume.get())
                if not played:
                    from tkinter import messagebox
                    messagebox.showerror("Edge TTS Test Failed", describe_playback_failure())
            except Exception as e:
                from tkinter import messagebox
                messagebox.showerror("Edge TTS Test Failed", f"Could not play test voice:\n{e}")
            finally:
                try:
                    os.unlink(tmp_path)
                except (OSError, NameError):
                    pass
                test_btn.configure(state="normal", text="Test Edge TTS")

        test_btn = tk.Button(voice_frame, text="Test Edge TTS", command=test_edge_voice)
        test_btn.pack(side="left", padx=2)

        # Wire edge sub-section elements to ai_tts_enabled + ai_edge_tts_enabled
        edge_elements = [voice_combo, show_all_check, test_btn]
        for child in edge_elements:
            set_enabled_when(child, enabled=[(vars.ai_tts_enabled, True), (vars.ai_edge_tts_enabled, True)])

        # ── POCKET-TTS sub-section ──
        pocket_frame = Frame(tts_section)
        pocket_frame.pack(fill="x", padx=(10, 0), pady=(4, 0))
        Label(pocket_frame, text="── Pocket-TTS (Local) ──", font=("", -1, "bold")).pack(anchor="w", pady=2)

        # Info text: directory paths
        from paths import Data
        from pocket_tts_engine import BUILTIN_VOICES, PocketTTSEngine

        voices_dir = Data.ROOT / "voices" / "pocket-tts"
        clones_dir = voices_dir / "clones"
        voices_dir.mkdir(parents=True, exist_ok=True)
        clones_dir.mkdir(parents=True, exist_ok=True)

        info_frame = Frame(pocket_frame)
        info_frame.pack(fill="x", pady=2)

        # Install-agnostic display: show paths relative to the repo root
        # (edgeware/data/...) instead of the user's full install path, so
        # the text is identical on Windows and Linux. as_posix() keeps
        # forward slashes on Windows.
        from paths import PATH
        try:
            rel_voices = voices_dir.relative_to(PATH.parent).as_posix()
        except ValueError:
            # Unusual install layout — fall back to the last path components
            rel_voices = "/".join(voices_dir.parts[-3:])
        rel_clones = f"{rel_voices}/clones"

        info_label = Label(
            info_frame,
            text=(
                f"Extra voices go in: {rel_voices}\n"
                f"Clone samples (.wav) go in: {rel_clones}"
            ),
            fg="gray",
            justify="left",
            cursor="question_arrow",
        )
        info_label.pack(anchor="w", padx=2)
        CreateToolTip(
            info_label,
            f"Full paths on this machine:\n"
            f"  voices: {voices_dir}\n"
            f"  clones: {clones_dir}",
        )

        # Voice source selector (builtin vs clone)
        source_val = vars.ai_pocket_tts_voice_source.get() or "builtin"
        if source_val not in ("builtin", "clone"):
            source_val = "builtin"
        source_var = StringVar(value=source_val)
        source_frame = Frame(pocket_frame)
        source_frame.pack(fill="x", pady=2)
        Label(source_frame, text="Voice source:").pack(side="left", padx=2)
        source_combo = ttk.Combobox(source_frame, values=["builtin", "clone"], textvariable=source_var, width=12, state="readonly")
        source_combo.pack(side="left", padx=2)

        def sync_voice_source(*_: object) -> None:
            vars.ai_pocket_tts_voice_source.set(source_var.get())

        source_var.trace_add("write", sync_voice_source)

        # Built-in voice dropdown
        builtin_voice_val = vars.ai_pocket_tts_builtin_voice.get() if vars.ai_pocket_tts_builtin_voice.get() else "alba"
        builtin_voice_var = StringVar(value=builtin_voice_val)
        builtin_frame = Frame(pocket_frame)
        builtin_frame.pack(fill="x", pady=2)
        Label(builtin_frame, text="Built-in voice:").pack(side="left", padx=2)
        builtin_combo = ttk.Combobox(builtin_frame, values=BUILTIN_VOICES, textvariable=builtin_voice_var, width=30, state="readonly")
        builtin_combo.pack(side="left", padx=2)

        def sync_builtin_voice(*_: object) -> None:
            vars.ai_pocket_tts_builtin_voice.set(builtin_voice_var.get())

        builtin_voice_var.trace_add("write", sync_builtin_voice)

        # Clone voice dropdown
        def refresh_clone_list() -> list[str]:
            return PocketTTSEngine.list_clone_voices()

        clone_list = refresh_clone_list()
        clone_val = vars.ai_pocket_tts_clone_voice.get() if vars.ai_pocket_tts_clone_voice.get() else ""
        # Migrate legacy full-path values to basenames
        if clone_val and (os.sep in clone_val or "/" in clone_val):
            clone_val = os.path.basename(clone_val)
            vars.ai_pocket_tts_clone_voice.set(clone_val)
        clone_voice_var = StringVar(value=clone_val if clone_val in clone_list else "")
        clone_frame = Frame(pocket_frame)
        clone_frame.pack(fill="x", pady=2)
        Label(clone_frame, text="Clone voice:").pack(side="left", padx=2)
        clone_combo = ttk.Combobox(clone_frame, values=clone_list if clone_list else ["(none found)"], textvariable=clone_voice_var, width=30, state="readonly")
        clone_combo.pack(side="left", padx=2)

        def sync_clone_voice(*_: object) -> None:
            chosen = clone_voice_var.get()
            vars.ai_pocket_tts_clone_voice.set(chosen if chosen and chosen != "(none found)" else "")

        clone_voice_var.trace_add("write", sync_clone_voice)

        # Grey out the voice dropdowns based on the selected source
        def apply_voice_source_state(*_: object) -> None:
            if not (vars.ai_tts_enabled.get() and vars.ai_pocket_tts_enabled.get()):
                return  # set_enabled_when owns the disabled visuals
            src = source_var.get()
            builtin_combo.configure(state="readonly" if src == "builtin" else "disabled")
            clone_combo.configure(state="readonly" if src == "clone" else "disabled")

        source_var.trace_add("write", apply_voice_source_state)
        vars.ai_tts_enabled.trace_add("write", apply_voice_source_state)
        vars.ai_pocket_tts_enabled.trace_add("write", apply_voice_source_state)
        apply_voice_source_state()

        # Refresh clone button
        def refresh_clones() -> None:
            new_list = refresh_clone_list()
            clone_combo.configure(values=new_list if new_list else ["(none found)"])
            if clone_voice_var.get() not in new_list:
                clone_voice_var.set("")

        refresh_btn = tk.Button(clone_frame, text="Refresh Clones", command=refresh_clones)
        refresh_btn.pack(side="left", padx=2)

        # Model download button + progress
        model_status_var = StringVar()
        model_status = PocketTTSEngine.model_status()
        if model_status == "ok":
            model_status_var.set("Model downloaded ✓")
            status_color = "green"
        elif model_status == "incomplete":
            model_status_var.set("Model incomplete — re-download")
            status_color = "orange"
        else:
            model_status_var.set("Not downloaded")
            status_color = "gray"

        download_btn_text = StringVar(value="Re-download" if model_status != "missing" else "Download Model")

        download_frame = Frame(pocket_frame)
        download_frame.pack(fill="x", pady=2)
        Label(download_frame, text="Model:").pack(side="left", padx=2)
        status_label = Label(download_frame, textvariable=model_status_var)
        status_label.configure(fg=status_color)
        status_label.pack(side="left", padx=2)

        def download_model_action() -> None:
            download_btn.configure(state="disabled", textvariable=download_btn_text)
            status_label.configure(text="Downloading...", fg="orange")

            engine = PocketTTSEngine()

            def poll():
                import time
                time.sleep(0.5)
                prog = engine.download_progress
                status_label.configure(text=prog.status_text)
                if prog.done:
                    status_label.configure(fg="green")
                    download_btn.configure(state="normal", textvariable=download_btn_text)
                    return
                if prog.error:
                    # Show the real error (stall watchdog / network / disk) so a
                    # failed download can't look like a silent no-op.
                    status_label.configure(text=prog.status_text, fg="red")
                    download_btn.configure(state="normal", textvariable=download_btn_text)
                    return
                pocket_frame.after(500, poll)

            engine.download_model()
            pocket_frame.after(500, poll)

        download_btn = tk.Button(download_frame, textvariable=download_btn_text, command=download_model_action)
        download_btn.pack(side="left", padx=2)

        # Pocket-TTS test button (follows the voice source selector)
        test_btn_text = StringVar(value="Test Voice")

        def active_voice_label() -> str:
            """Human-readable name of the voice the test button will use."""
            if source_var.get() == "clone":
                chosen = clone_voice_var.get()
                if chosen and chosen != "(none found)":
                    return chosen
                return "no clone selected"
            return builtin_voice_var.get() or "alba"

        def update_test_label(*_: object) -> None:
            test_btn_text.set(f"Test Voice ({active_voice_label()})")

        source_var.trace_add("write", update_test_label)
        builtin_voice_var.trace_add("write", update_test_label)
        clone_voice_var.trace_add("write", update_test_label)
        update_test_label()

        def test_pocket_voice() -> None:
            src = source_var.get()
            chosen_builtin = builtin_voice_var.get()
            chosen_clone = clone_voice_var.get()
            if chosen_clone == "(none found)":
                chosen_clone = ""

            # Warn early if testing a clone that doesn't exist
            if src == "clone" and not chosen_clone:
                from tkinter import messagebox
                messagebox.showwarning(
                    "Pocket-TTS",
                    "No clone voice selected. Place a .wav file in the clones folder, "
                    "hit Refresh Clones, and pick it from the dropdown.",
                )
                return

            test_btn_p.configure(state="disabled", textvariable=test_btn_text)
            test_btn_text.set("Checking...")

            # Model missing? Auto-download kicks in during engine load (see
            # PocketTTSEngine.ensure_loaded) — tell the user a big download is
            # starting rather than dead-ending here.
            if PocketTTSEngine.model_status() != "ok":
                from tkinter import messagebox
                messagebox.showinfo(
                    "Pocket-TTS",
                    "Model not downloaded yet — starting automatic download "
                    "(~209 MB). The test will begin once it finishes.\n"
                    "(If it stalls or fails, the Download Model button can "
                    "retry it manually.)",
                )
                test_btn_p.configure(state="normal", textvariable=test_btn_text)
                update_test_label()

            from pocket_tts_engine import get_engine
            from threading import Thread

            engine = get_engine(
                builtin_voice=chosen_builtin,
                clone_voice=chosen_clone,
                voice_source=src,
                cleanup_symbols=vars.ai_tts_cleanup_symbols.get(),
            )

            # Run download + load + synthesize + play all in a background thread
            # so the Tk main thread never blocks.
            result = {"done": False, "ok": False, "error": None}

            def _run_test():
                import tempfile
                from audio_playback import play_audio_file, describe_playback_failure

                # Pocket-TTS synthesizes WAV (not MP3) — use a .wav temp file so
                # synthesize() writes straight to the final path with no rename.
                fd, tmp_path = tempfile.mkstemp(suffix=".wav")
                os.close(fd)
                try:
                    sample_text = "Hello gooner. Ready to get corrupted?"
                    if engine.synthesize(sample_text, tmp_path):
                        if play_audio_file(tmp_path, volume=vars.ai_tts_volume.get()):
                            result["ok"] = True
                        else:
                            result["error"] = describe_playback_failure()
                    else:
                        result["error"] = "Synthesis failed. Check the log for details."
                except Exception as e:
                    result["error"] = str(e)
                finally:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                    result["done"] = True

            Thread(target=_run_test, daemon=True).start()

            def poll_test():
                if not result["done"]:
                    # While the model auto-download is in flight, mirror its
                    # progress on the button (same progress object the
                    # Download button polls).
                    prog = engine.download_progress
                    if (
                        prog is not None
                        and not prog.done
                        and not prog.error
                        and prog.percent < 100
                    ):
                        test_btn_text.set(f"Downloading model… {prog.percent}%")
                    else:
                        test_btn_text.set("Working… (download + synthesize)")
                    pocket_frame.after(400, poll_test)
                    return
                if not result["ok"] and result["error"]:
                    from tkinter import messagebox
                    messagebox.showerror("Pocket-TTS Test Failed", result["error"])
                test_btn_p.configure(state="normal", textvariable=test_btn_text)
                update_test_label()

            pocket_frame.after(400, poll_test)

        test_btn_p = tk.Button(builtin_frame, textvariable=test_btn_text, command=test_pocket_voice)
        test_btn_p.pack(side="left", padx=2)

        # Wire pocket sub-section elements to ai_tts_enabled + ai_pocket_tts_enabled
        pocket_elements = [source_combo, builtin_combo, clone_combo, refresh_btn, download_btn, test_btn_p]
        for child in pocket_elements:
            set_enabled_when(child, enabled=[(vars.ai_tts_enabled, True), (vars.ai_pocket_tts_enabled, True)])
        # Re-apply source-based greying (set_enabled_when's initial reset
        # overrides the combo states above)
        apply_voice_source_state()

        # Voice file entry (legacy, for manual path override)
        pocket_file_frame = Frame(pocket_frame)
        pocket_file_frame.pack(fill="x", pady=2)
        Label(pocket_file_frame, text="Custom voice file path (overrides above):").pack(side="left", padx=2)
        pocket_file_entry = Entry(pocket_file_frame, textvariable=vars.ai_pocket_tts_voice_file, width=40)
        pocket_file_entry.pack(side="left", padx=2)
        set_enabled_when(pocket_file_entry, enabled=[(vars.ai_tts_enabled, True), (vars.ai_pocket_tts_enabled, True)])
        ConfigMessage(pocket_frame, "(path to a .wav/.mp3 voice sample)").pack()

        # TTS frequency
        tts_freq_frame = Frame(tts_section)
        tts_freq_frame.pack(fill="x", pady=2)
        Label(tts_freq_frame, text="Forced TTS frequency (turns):").pack(side="left", padx=2)
        tts_freq_entry = Entry(tts_freq_frame, textvariable=vars.ai_forced_tts_frequency, width=8)
        tts_freq_entry.pack(side="left", padx=2)
        set_enabled_when(tts_freq_entry, enabled=(vars.ai_tts_enabled, True))
        ConfigMessage(tts_section, "(default: 8, turns between forced TTS checks)").pack()

        # TTS min interval (time cap)
        tts_interval_frame = Frame(tts_section)
        tts_interval_frame.pack(fill="x", pady=2)
        Label(tts_interval_frame, text="Min interval (seconds):").pack(side="left", padx=2)
        tts_interval_entry = Entry(tts_interval_frame, textvariable=vars.ai_forced_tts_min_interval, width=8)
        tts_interval_entry.pack(side="left", padx=2)
        set_enabled_when(tts_interval_entry, enabled=(vars.ai_tts_enabled, True))
        ConfigMessage(tts_section, "(default: 15, min seconds between forced TTS fires)").pack()

        # TTS cleanup symbols (which characters to scrub from spoken text)
        tts_cleanup_frame = Frame(tts_section)
        tts_cleanup_frame.pack(fill="x", pady=2)
        Label(tts_cleanup_frame, text="TTS cleanup symbols (comma-separated):").pack(side="left", padx=2)
        tts_cleanup_entry = Entry(tts_cleanup_frame, textvariable=vars.ai_tts_cleanup_symbols, width=24)
        tts_cleanup_entry.pack(side="left", padx=2)
        set_enabled_when(tts_cleanup_entry, enabled=(vars.ai_tts_enabled, True))
        ConfigMessage(tts_section, "(default: ~) Comma-separated symbols to replace with a pause before TTS. Blank = no cleanup. e.g. ~,*").pack()

        # Character Personality section
        char_section = ConfigSection(self.viewPort, "Character Personality", "Choose a character card to shape the AI's personality and tone. Character cards are SillyTavern-compatible (PNG or JSON). Cards are loaded from the characters directory: edgeware/data/characters")
        char_section.pack()

        # Character card selector
        from character_cards import scan_character_directory, default_card

        char_dir = Data.CHARACTERS
        if not char_dir.is_dir():
            char_dir.mkdir(parents=True, exist_ok=True)

        # Build card list for dropdown
        cards = scan_character_directory(char_dir)
        card_names = ["default"]
        # Pull the "default" row live from default_card() so it never drifts
        # from the actual card (was a hardcoded label that went stale).
        card_descriptions = {"default": default_card().description}
        for c in cards:
            card_names.append(c.name)
            card_descriptions[c.name] = c.description if c.description else c.name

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

        # Card preview — read-only scrollable text box, so long descriptions show in full
        char_preview_frame = Frame(char_section)
        char_preview_frame.pack(fill="x", pady=2)
        char_preview_text = Text(char_preview_frame, height=6, width=60, wrap="word", relief="solid", borderwidth=1)
        char_preview_vsb = ttk.Scrollbar(char_preview_frame, orient="vertical", command=char_preview_text.yview)
        char_preview_text.configure(yscrollcommand=char_preview_vsb.set)
        char_preview_vsb.pack(side="right", fill="y")
        char_preview_text.pack(side="left", fill="both", expand=True)
        set_enabled_when(char_preview_frame, enabled=(vars.ai_enabled, True))

        def _set_char_preview(desc: str) -> None:
            char_preview_text.configure(state="normal")
            char_preview_text.delete("1.0", "end")
            char_preview_text.insert("1.0", desc)
            char_preview_text.see("1.0")
            char_preview_text.configure(state="disabled")

        # Keep the preview read-only even when the AI-enabled toggle flips state to normal.
        # Traces fire newest-first, so re-lock on the next idle tick to beat set_enabled_when's state setter.
        def _keep_preview_readonly(*_: object) -> None:
            char_preview_frame.winfo_toplevel().after(0, lambda: char_preview_text.configure(state="disabled"))
        vars.ai_enabled.trace_add("write", _keep_preview_readonly)

        _set_char_preview(card_descriptions.get(char_var.get(), ""))

        # Update preview on card change
        def update_char_preview(*_: object) -> None:
            name = char_var.get()
            _set_char_preview(card_descriptions.get(name, ""))
        char_var.trace_add("write", update_char_preview)

        # Experience Card section — shapes HOW the session plays out (voice, tier arc, task wording)
        exp_section = ConfigSection(self.viewPort, "Experience Card", "Choose an experience card to shape HOW the session plays out: the narrator's voice, the tier arc, and the wording of every AI line. Cards are JSON files in edgeware/data/experiences — add your own and pick it here.")
        exp_section.pack()

        # Experience card selector (same pattern as the character card above)
        from pathlib import Path as _ExpPath
        from experience_cards import scan_experience_directory, default_experience

        exp_dir = Data.EXPERIENCES
        if not exp_dir.is_dir():
            exp_dir.mkdir(parents=True, exist_ok=True)

        # Build card list for dropdown. The rows are FILE STEMS (the value the
        # config stores and the engine resolves against <stem>.json), not the
        # parsed card name — a template can carry a display name identical to
        # the built-in default, which would show as a confusing duplicate row.
        exp_cards = scan_experience_directory(exp_dir)
        exp_names = ["default"]
        # Pull the "default" row live from default_experience() so it never drifts.
        exp_descriptions = {"default": default_experience().description}
        for c in exp_cards:
            stem = _ExpPath(c.source_file).stem
            exp_names.append(stem)
            exp_descriptions[stem] = (c.description or f"{c.name} — built-in default experience (see template)") if stem == "default" else (c.description or c.name)

        # Create a StringVar-backed dropdown for experience card selection
        exp_var = StringVar(value=vars.ai_experience_card.get() if vars.ai_experience_card.get() in exp_names else "default")
        exp_dropdown_frame = Frame(exp_section)
        exp_dropdown_frame.pack(fill="x", pady=2)
        Label(exp_dropdown_frame, text="Experience Card:").pack(side="left", padx=2)
        exp_dropdown = OptionMenu(exp_dropdown_frame, exp_var, *exp_names)
        exp_dropdown.configure(width=25)
        exp_dropdown.pack(side="left", padx=2)
        set_enabled_when(exp_dropdown, enabled=(vars.ai_enabled, True))

        # Sync dropdown back to vars
        def sync_exp_card(*_: object) -> None:
            vars.ai_experience_card.set(exp_var.get())
        exp_var.trace_add("write", sync_exp_card)

        # Card preview — read-only scrollable text box, so long descriptions show in full
        exp_preview_frame = Frame(exp_section)
        exp_preview_frame.pack(fill="x", pady=2)
        exp_preview_text = Text(exp_preview_frame, height=6, width=60, wrap="word", relief="solid", borderwidth=1)
        exp_preview_vsb = ttk.Scrollbar(exp_preview_frame, orient="vertical", command=exp_preview_text.yview)
        exp_preview_text.configure(yscrollcommand=exp_preview_vsb.set)
        exp_preview_vsb.pack(side="right", fill="y")
        exp_preview_text.pack(side="left", fill="both", expand=True)
        set_enabled_when(exp_preview_frame, enabled=(vars.ai_enabled, True))

        def _set_exp_preview(desc: str) -> None:
            exp_preview_text.configure(state="normal")
            exp_preview_text.delete("1.0", "end")
            exp_preview_text.insert("1.0", desc)
            exp_preview_text.see("1.0")
            exp_preview_text.configure(state="disabled")

        # Keep the preview read-only even when the AI-enabled toggle flips state to normal.
        # Traces fire newest-first, so re-lock on the next idle tick to beat set_enabled_when's state setter.
        def _keep_exp_preview_readonly(*_: object) -> None:
            exp_preview_frame.winfo_toplevel().after(0, lambda: exp_preview_text.configure(state="disabled"))
        vars.ai_enabled.trace_add("write", _keep_exp_preview_readonly)

        _set_exp_preview(exp_descriptions.get(exp_var.get(), ""))

        # Update preview on card change
        def update_exp_preview(*_: object) -> None:
            name = exp_var.get()
            _set_exp_preview(exp_descriptions.get(name, ""))
        exp_var.trace_add("write", update_exp_preview)

        # Custom Prompt Injection (free-form text, injected into every AI prompt)
        inject_section = ConfigSection(self.viewPort, "Custom Prompt Injection", "Free-form text injected verbatim into every AI prompt. Use it for anything — describe yourself (name, personality, preferences) or shape how you want the session to go. Leave blank if you don't need it.")
        inject_section.pack()

        user_desc_frame = Frame(inject_section)
        user_desc_frame.pack(fill="x", pady=2)
        Label(user_desc_frame, text="Custom prompt injection (optional):").pack(side="left", padx=2)
        user_desc_text = Text(user_desc_frame, height=3, width=40)
        user_desc_text.pack(side="left", padx=2, fill="both", expand=True)
        user_desc_text.insert("1.0", vars.ai_user_description.get())
        set_enabled_when(user_desc_text, enabled=(vars.ai_enabled, True))

        def sync_user_desc() -> None:
            vars.ai_user_description.set(user_desc_text.get("1.0", "end-1c").strip())
        user_desc_text.bind("<KeyRelease>", lambda _: sync_user_desc())

        # User Descriptors section (for TTS personalization)
        desc_section = ConfigSection(self.viewPort, "TTS Personalization", "Physical descriptors and nicknames. Pick a value for each part — 'none' if you don't have one. The AI is told exactly what the user has, so it always uses the right body parts.")
        desc_section.pack()

        # Descriptor dropdowns
        desc_row = ConfigRow(desc_section)
        desc_row.pack()

        sex_options = ["not_set", "boy", "girl"]
        cock_options = ["not_set", "none", "small", "solid", "large", "huge"]
        testicle_options = ["not_set", "none", "small", "modest", "large", "huge"]
        pussy_options = ["not_set", "none", "tight", "loose", "gaping"]
        breast_options = ["not_set", "none", "small", "perky", "large", "massive"]

        sex_var = StringVar(value=vars.user_sex.get() if vars.user_sex.get() else "not_set")
        cock_var = StringVar(value=vars.user_cock_size.get() if vars.user_cock_size.get() else "not_set")
        testicle_var = StringVar(value=vars.user_testicle_size.get() if vars.user_testicle_size.get() else "not_set")
        pussy_var = StringVar(value=vars.user_pussy.get() if vars.user_pussy.get() else "not_set")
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
        make_dropdown(desc_row, "Pussy:", pussy_options, pussy_var, vars.user_pussy, 1, 2)
        make_dropdown(desc_row, "Breast size:", breast_options, breast_var, vars.user_breast_size, 2, 0)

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
        bar_section = ConfigSection(self.viewPort, "Corruption Bar (Visual Feedback)", "A floating, borderless bar at the top-center showing corruption level, XP progress, and color gradient.")
        bar_section.pack()

        bar_row = ConfigRow(bar_section)
        bar_row.pack()
        bar_toggle = ConfigToggle(bar_row, "Show Corruption Bar", variable=vars.ai_corruption_bar)
        bar_toggle.grid(0, 0)

        # XP System Info
        xp_section = ConfigSection(self.viewPort, "XP System (Auto-Advance Corruption)",
            "XP accumulates from time and user actions, spam close like a naughty gooner and you will get some xp and maybe... you will get punished for your behavior.\n\n"
            "Corruption floors are generated dynamically at startup based on mood count, pre-analysis, and user config.\n\n"
            "Min/max levels, delays, and popup rates are all configurable.")
        xp_section.pack()

        # Corruption levels reference
        levels_ref = ConfigSection(self.viewPort, "Corruption Levels",
            "With dynamic floors, levels scale based on your mood count.\n\n"
            "Early levels start gentle (low popup rates, long delays).\n"
            "Later levels ramp up videos/audio.")
        levels_ref.pack()
