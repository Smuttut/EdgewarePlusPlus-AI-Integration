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
import tkinter as tk
from tkinter import (
    Checkbutton,
    Entry,
    Frame,
    Label,
    StringVar,
    filedialog,
    messagebox,
)

from config.vars import Vars
from config.window.widgets.layout import ConfigRow, ConfigSection, set_enabled_when
from config.window.widgets.scroll_frame import ScrollFrame


INTRO_TEXT = "Configure the dynamic corruption path generation. These settings control how the AI generates corruption levels, escalation curves, delay timing, special level placement, and XP thresholds. All changes take effect on the next session start. Export your config to share with other gooners~"


def _make_int_entry(parent: Frame, label: str, var, width: int = 8, hint: str = "", enabled_var=None) -> Entry:
    frame = Frame(parent)
    frame.pack(fill="x", pady=2)
    Label(frame, text=label).pack(side="left", padx=2)
    entry = Entry(frame, textvariable=var, width=width)
    entry.pack(side="left", padx=2)
    if hint:
        Label(frame, text=f"({hint})").pack(side="left", padx=2)
    if enabled_var is not None:
        set_enabled_when(entry, enabled=(enabled_var, True))
    return entry


class AICorruptionTab(ScrollFrame):
    def __init__(self, vars: Vars) -> None:
        super().__init__()

        # --- Level Count ---
        level_section = ConfigSection(self.viewPort, "Level Count", "Controls the total number of corruption levels. Minimum and maximum bounds are enforced — All moods get their own solo levels based on intensity from pre-analysis and then mixed levels after that, so total levels is mood count x 2 but you can also cap the max.")
        level_section.pack()

        _make_int_entry(level_section, "Min levels:", vars.ai_corruption_min_levels, hint="(default: 4)", enabled_var=vars.ai_enabled)
        _make_int_entry(level_section, "Max levels:", vars.ai_corruption_max_levels, hint="(default: 16)", enabled_var=vars.ai_enabled)

        # --- Delay Curve ---
        delay_section = ConfigSection(self.viewPort, "Delay Curve", "Controls turn/popups delay timing. Start is the delay at level 1, minimum is the fastest delay, and decay (0-100%) controls how steeply delay drops. Lower decay = faster escalation. The AI sets the delay on every level up between the start and min numbers. The Start delay decays down towards the Min delay as levels progress based on Decay rate forcing the AI to increase intensity as levels progress.")
        delay_section.pack()

        _make_int_entry(delay_section, "Start delay (ms):", vars.ai_corruption_delay_start_ms, hint="(default: 8000)", enabled_var=vars.ai_enabled)
        _make_int_entry(delay_section, "Min delay (ms):", vars.ai_corruption_delay_min_ms, hint="(default: 750)", enabled_var=vars.ai_enabled)
        _make_int_entry(delay_section, "Decay rate (%):", vars.ai_corruption_delay_decay, hint="(default: 35, lower = faster)", enabled_var=vars.ai_enabled)

        # --- Escalation Curves ---
        esc_section = ConfigSection(self.viewPort, "Escalation Curves", "Controls popup/video/audio/prompt/subliminal probability ranges. Start is the minimum chance at level 1, end is the maximum at the last level. Values interpolate linearly between start and end across levels. Similar to Delay curves the AI sets a value between start and end caps each level up.")
        esc_section.pack()

        _make_int_entry(esc_section, "Popup start (%):", vars.ai_corruption_popup_start, hint="(default: 30)", enabled_var=vars.ai_enabled)
        _make_int_entry(esc_section, "Popup end (%):", vars.ai_corruption_popup_end, hint="(default: 100)", enabled_var=vars.ai_enabled)
        _make_int_entry(esc_section, "Video start (%):", vars.ai_corruption_vid_start, hint="(default: 5)", enabled_var=vars.ai_enabled)
        _make_int_entry(esc_section, "Video end (%):", vars.ai_corruption_vid_end, hint="(default: 80)", enabled_var=vars.ai_enabled)
        _make_int_entry(esc_section, "Audio start (%):", vars.ai_corruption_audio_start, hint="(default: 10)", enabled_var=vars.ai_enabled)
        _make_int_entry(esc_section, "Audio end (%):", vars.ai_corruption_audio_end, hint="(default: 100)", enabled_var=vars.ai_enabled)
        _make_int_entry(esc_section, "Prompt start (%):", vars.ai_corruption_prompt_start, hint="(default: 2)", enabled_var=vars.ai_enabled)
        _make_int_entry(esc_section, "Prompt end / cap (%):", vars.ai_corruption_prompt_end, hint="(default: 3)", enabled_var=vars.ai_enabled)
        _make_int_entry(esc_section, "Subliminal start (%):", vars.ai_corruption_subliminal_start, hint="(default: 0)", enabled_var=vars.ai_enabled)
        _make_int_entry(esc_section, "Subliminal end / cap (%):", vars.ai_corruption_subliminal_end, hint="(default: 0)", enabled_var=vars.ai_enabled)

        # --- Volume ---
        vol_section = ConfigSection(self.viewPort, "Volume Ranges", "Controls video/audio volume ranges across corruption levels.")
        vol_section.pack()

        _make_int_entry(vol_section, "Volume start (%):", vars.ai_corruption_volume_start, hint="(default: 40)", enabled_var=vars.ai_enabled)
        _make_int_entry(vol_section, "Volume end (%):", vars.ai_corruption_volume_end, hint="(default: 100)", enabled_var=vars.ai_enabled)

        # --- Special Levels ---
        special_section = ConfigSection(self.viewPort, "Special Levels", "Denial and hypno levels are randomly placed during session start. Chance controls the probability each type appears. Normal hypno cap is for all levels. Special levels start at mood_count + offset.")
        special_section.pack()

        _make_int_entry(special_section, "Denial chance (%):", vars.ai_corruption_denial_chance, hint="(default: 50)", enabled_var=vars.ai_enabled)
        _make_int_entry(special_section, "Hypno chance (%):", vars.ai_corruption_hypno_chance, hint="(default: 50)", enabled_var=vars.ai_enabled)
        _make_int_entry(special_section, "Normal hypno cap (%):", vars.ai_corruption_normal_hypno_cap, hint="(default: 5)", enabled_var=vars.ai_enabled)
        _make_int_entry(special_section, "Special start offset:", vars.ai_corruption_special_start_offset, hint="(default: 2, added to mood_count)", enabled_var=vars.ai_enabled)

        # --- Caps ---
        caps_section = ConfigSection(self.viewPort, "Caps & Limits", "Controls the notification and moving chance curves. Start is the value at level 1, cap is the maximum at the last level. Passive movement follows the start→cap curve; spam closes add a 5%-minimum movement bump capped by the spam cap.")
        caps_section.pack()

        _make_int_entry(caps_section, "Notification start (%):", vars.ai_corruption_notification_start, hint="(default: 0)", enabled_var=vars.ai_enabled)
        _make_int_entry(caps_section, "Notification cap (%):", vars.ai_corruption_notification_cap, hint="(default: 50)", enabled_var=vars.ai_enabled)
        _make_int_entry(caps_section, "Moving chance start (%):", vars.ai_corruption_moving_start, hint="(default: 0)", enabled_var=vars.ai_enabled)
        _make_int_entry(caps_section, "Moving chance cap (%):", vars.ai_corruption_moving_cap, hint="(default: 10)", enabled_var=vars.ai_enabled)
        _make_int_entry(caps_section, "Moving spam cap (%):", vars.ai_corruption_moving_spam_cap, hint="(default: 10)", enabled_var=vars.ai_enabled)

        # --- XP System ---
        xp_section = ConfigSection(self.viewPort, "XP System", "Controls how much XP you earn per turn from simply existing, and how XP thresholds scale as you level up. Higher XP per turn = faster corruption progression. Escalation mode controls whether thresholds stay flat or grow exponentially. Growth factor (1-30) controls how steep the curve is — higher = harder to level up at late levels.")
        xp_section.pack()

        _make_int_entry(xp_section, "XP per turn (hundredths):", vars.ai_xp_time_per_turn, hint="(default: 50 = .5 XP/turn)", enabled_var=vars.ai_enabled)
        _make_int_entry(xp_section, "Growth factor (%):", vars.ai_xp_growth_factor, hint="(default: 12, 1-30)", enabled_var=vars.ai_enabled)
        _make_int_entry(xp_section, "Spam close XP (% of threshold):", vars.ai_xp_spam_close_pct, hint="(default: 20, 0-100, 0 = disable)", enabled_var=vars.ai_enabled)

        # Escalation mode dropdown
        mode_frame = Frame(xp_section)
        mode_frame.pack(fill="x", pady=2)
        Label(mode_frame, text="Escalation mode:").pack(side="left", padx=2)
        mode_var = tk.StringVar(value=vars.ai_xp_escalation_mode.get())
        mode_menu = tk.OptionMenu(mode_frame, mode_var, "flat", "escalating")
        mode_menu.pack(side="left", padx=2)
        Label(mode_frame, text="(default: escalating)").pack(side="left", padx=2)
        vars.ai_xp_escalation_mode = mode_var

        # --- Buttonless Burst ---
        burst_section = ConfigSection(self.viewPort, "Buttonless Burst", "When you spam-close popups, there's a chance a buttonless burst triggers automatically — removing close buttons and making popups unclickable. Set auto-trigger to 0 to disable.")
        burst_section.pack()

        _make_int_entry(burst_section, "Auto-trigger chance on spam close (%):", vars.ai_buttonless_burst_chance, hint="(default: 25)", enabled_var=vars.ai_enabled)
        _make_int_entry(burst_section, "Burst duration (turns):", vars.ai_buttonless_burst_turns, hint="(default: 15, )", enabled_var=vars.ai_enabled)
        _make_int_entry(burst_section, "Max bursts per level:", vars.ai_buttonless_bursts_per_level, hint="(default: 1, -1 = unlimited)", enabled_var=vars.ai_enabled)
        _make_int_entry(burst_section, "Spam close window (seconds):", vars.ai_spam_close_window, hint="(default: 5, 5 closes to trigger)", enabled_var=vars.ai_enabled)

        # --- Theme ---
        theme_ui_section = ConfigSection(self.viewPort, "Theme")
        theme_ui_section.pack()
        theme_ui_checkbox = Checkbutton(theme_ui_section, text="Allow the AI to change the UI theme per level", variable=vars.ai_theme_change)
        theme_ui_checkbox.pack(anchor="w")
        set_enabled_when(theme_ui_checkbox, enabled=(vars.ai_enabled, True))

        # --- JSON Import/Export ---
        io_section = ConfigSection(self.viewPort, "Import / Export Corruption Config", "Save your corruption settings to a JSON file to share with others, or load a file to apply someone else's settings. A reset button restores all corruption settings to their defaults.")
        io_section.pack()

        io_row = ConfigRow(io_section)
        io_row.pack()

        export_btn = tk.Button(io_row, text="Export Config", command=lambda: self._export_config(vars))
        export_btn.grid(row=0, column=0, padx=5, pady=5)

        import_btn = tk.Button(io_row, text="Import Config", command=lambda: self._import_config(vars))
        import_btn.grid(row=0, column=1, padx=5, pady=5)

        reset_btn = tk.Button(io_row, text="Reset to Defaults", command=lambda: self._reset_config(vars))
        reset_btn.grid(row=0, column=2, padx=5, pady=5)

    # --- Corruption-specific config keys for import/export ---
    CORRUPTION_KEYS = [
        "aiCorruptionMinLevels",
        "aiCorruptionMaxLevels",
        "aiCorruptionDelayStartMs",
        "aiCorruptionDelayMinMs",
        "aiCorruptionDelayDecay",
        "aiCorruptionPopupStart",
        "aiCorruptionPopupEnd",
        "aiCorruptionVidStart",
        "aiCorruptionVidEnd",
        "aiCorruptionAudioStart",
        "aiCorruptionAudioEnd",
        "aiCorruptionVolumeStart",
        "aiCorruptionVolumeEnd",
        "aiCorruptionDenialChance",
        "aiCorruptionHypnoChance",
        "aiCorruptionNormalHypnoCap",
        "aiCorruptionPromptStart",
        "aiCorruptionPromptEnd",
        "aiCorruptionSubliminalStart",
        "aiCorruptionSubliminalEnd",
        "aiCorruptionNotificationStart",
        "aiCorruptionNotificationCap",
        "aiCorruptionMovingStart",
        "aiCorruptionMovingCap",
        "aiCorruptionMovingSpamCap",
        "aiCorruptionSpecialStartOffset",
        "aiXpTimePerTurn",
        "aiXpEscalationMode",
        "aiXpGrowthFactor",
        "aiXpSpamClosePct",
        "aiButtonlessBurstChance",
        "aiButtonlessBurstTurns",
        "aiButtonlessBurstsPerLevel",
        "aiSpamCloseWindow",
    ]

    CORRUPTION_DEFAULTS = {
        "aiCorruptionMinLevels": 4,
        "aiCorruptionMaxLevels": 16,
        "aiCorruptionDelayStartMs": 8000,
        "aiCorruptionDelayMinMs": 750,
        "aiCorruptionDelayDecay": 35,
        "aiCorruptionPopupStart": 30,
        "aiCorruptionPopupEnd": 100,
        "aiCorruptionVidStart": 5,
        "aiCorruptionVidEnd": 80,
        "aiCorruptionAudioStart": 10,
        "aiCorruptionAudioEnd": 100,
        "aiCorruptionVolumeStart": 40,
        "aiCorruptionVolumeEnd": 100,
        "aiCorruptionDenialChance": 50,
        "aiCorruptionHypnoChance": 50,
        "aiCorruptionNormalHypnoCap": 5,
        "aiCorruptionPromptStart": 2,
        "aiCorruptionPromptEnd": 3,
        "aiCorruptionSubliminalStart": 0,
        "aiCorruptionSubliminalEnd": 0,
        "aiCorruptionNotificationStart": 0,
        "aiCorruptionNotificationCap": 50,
        "aiCorruptionMovingStart": 0,
        "aiCorruptionMovingCap": 10,
        "aiCorruptionMovingSpamCap": 10,
        "aiCorruptionSpecialStartOffset": 2,
        "aiXpTimePerTurn": 50,
        "aiXpEscalationMode": "escalating",
        "aiXpGrowthFactor": 12,
        "aiXpSpamClosePct": 20,
        "aiButtonlessBurstChance": 25,
        "aiButtonlessBurstTurns": 15,
        "aiButtonlessBurstsPerLevel": 1,
        "aiSpamCloseWindow": 5,
    }

    # Var name mapping (config key -> vars attribute)
    KEY_TO_VAR = {
        "aiCorruptionMinLevels": "ai_corruption_min_levels",
        "aiCorruptionMaxLevels": "ai_corruption_max_levels",
        "aiCorruptionDelayStartMs": "ai_corruption_delay_start_ms",
        "aiCorruptionDelayMinMs": "ai_corruption_delay_min_ms",
        "aiCorruptionDelayDecay": "ai_corruption_delay_decay",
        "aiCorruptionPopupStart": "ai_corruption_popup_start",
        "aiCorruptionPopupEnd": "ai_corruption_popup_end",
        "aiCorruptionVidStart": "ai_corruption_vid_start",
        "aiCorruptionVidEnd": "ai_corruption_vid_end",
        "aiCorruptionAudioStart": "ai_corruption_audio_start",
        "aiCorruptionAudioEnd": "ai_corruption_audio_end",
        "aiCorruptionVolumeStart": "ai_corruption_volume_start",
        "aiCorruptionVolumeEnd": "ai_corruption_volume_end",
        "aiCorruptionDenialChance": "ai_corruption_denial_chance",
        "aiCorruptionHypnoChance": "ai_corruption_hypno_chance",
        "aiCorruptionNormalHypnoCap": "ai_corruption_normal_hypno_cap",
        "aiCorruptionPromptStart": "ai_corruption_prompt_start",
        "aiCorruptionPromptEnd": "ai_corruption_prompt_end",
        "aiCorruptionSubliminalStart": "ai_corruption_subliminal_start",
        "aiCorruptionSubliminalEnd": "ai_corruption_subliminal_end",
        "aiCorruptionNotificationStart": "ai_corruption_notification_start",
        "aiCorruptionNotificationCap": "ai_corruption_notification_cap",
        "aiCorruptionMovingStart": "ai_corruption_moving_start",
        "aiCorruptionMovingCap": "ai_corruption_moving_cap",
        "aiCorruptionMovingSpamCap": "ai_corruption_moving_spam_cap",
        "aiCorruptionSpecialStartOffset": "ai_corruption_special_start_offset",
        "aiXpTimePerTurn": "ai_xp_time_per_turn",
        "aiXpEscalationMode": "ai_xp_escalation_mode",
        "aiXpGrowthFactor": "ai_xp_growth_factor",
        "aiXpSpamClosePct": "ai_xp_spam_close_pct",
        "aiButtonlessBurstChance": "ai_buttonless_burst_chance",
        "aiButtonlessBurstTurns": "ai_buttonless_burst_turns",
        "aiButtonlessBurstsPerLevel": "ai_buttonless_bursts_per_level",
        "aiSpamCloseWindow": "ai_spam_close_window",
    }

    def _export_config(self, vars: Vars) -> None:
        """Export current corruption settings to a JSON file."""
        data = {}
        for key in self.CORRUPTION_KEYS:
            var_name = self.KEY_TO_VAR[key]
            var = getattr(vars, var_name, None)
            if var is not None:
                data[key] = var.get()

        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
            initialfile="edgeware_corruption_config.json",
            title="Export Corruption Config",
        )
        if not path:
            return

        try:
            with open(path, "w") as f:
                json.dump(data, f, indent=2)
            messagebox.showinfo("Export Success", f"Corruption config exported to:\n{path}")
        except Exception as e:
            messagebox.showerror("Export Failed", f"Could not save file:\n{e}")

    def _import_config(self, vars: Vars) -> None:
        """Import corruption settings from a JSON file."""
        path = filedialog.askopenfilename(
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
            title="Import Corruption Config",
        )
        if not path:
            return

        try:
            with open(path, "r") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            messagebox.showerror("Import Failed", f"Could not read file:\n{e}")
            return

        # Validate and apply
        errors = []
        for key, value in data.items():
            if key not in self.KEY_TO_VAR:
                errors.append(f"Unknown key: {key}")
                continue
            var_name = self.KEY_TO_VAR[key]
            var = getattr(vars, var_name, None)
            if var is None:
                errors.append(f"Missing var for key: {key}")
                continue
            try:
                if key == "aiXpEscalationMode":
                    var.set(str(value))
                else:
                    var.set(int(value))
            except (ValueError, TypeError):
                errors.append(f"Invalid value for {key}: {value}")

        if errors:
            messagebox.showwarning("Import Warnings", f"Applied successfully, but:\n" + "\n".join(errors))
        else:
            messagebox.showinfo("Import Success", "Corruption config imported successfully!")

    def _reset_config(self, vars: Vars) -> None:
        """Reset all corruption settings to defaults."""
        if not messagebox.askyesno("Reset Config", "Reset all corruption settings to defaults?\n\nThis cannot be undone."):
            return

        for key, default_val in self.CORRUPTION_DEFAULTS.items():
            var_name = self.KEY_TO_VAR[key]
            var = getattr(vars, var_name, None)
            if var is not None:
                var.set(default_val)

        messagebox.showinfo("Reset Complete", "All corruption settings restored to defaults.")
