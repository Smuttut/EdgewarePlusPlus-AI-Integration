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
import base64
import json
import logging
import random
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock, Thread
from typing import Any

import edge_tts
import urllib.error
import urllib.request
from config.settings import Settings
from pack import Pack
from pack.data import CorruptionLevel, MoodSet
from state import State


@dataclass
class AIAction:
    """A single action the AI wants to perform."""
    action: str
    params: dict[str, Any] = field(default_factory=dict)


# Corruption system is 1-indexed (1-12). Values are MINIMUM FLOORS — AI can go higher.
# Delay is the primary throttle. Mimics Addi pack arc: lazy → flood → heavy → clear → burst → chaos
# Denial: 0% for L1-7, 10%+ for L8+. Hypno: 0% for L1-7, 5-10% for L8-12.
# movingChance: max 10%, used to make popups chase the user when they close too many.
# timeoutPopups: enabled dynamically when popup count gets high to prevent lag.

# Dynamic corruption floors — generated at startup based on mood count + pre-analysis
# Structure: dict keyed by level number (1-indexed)
CORRUPTION_FLOORS: dict[int, dict] = {}
MAX_CORRUPTION_LEVEL = 0


def generate_dynamic_corruption_floors(pre_analysis_cache: dict[str, Any], settings: Any = None) -> dict[int, dict]:
    """Generate corruption floors dynamically based on mood count, pre-analysis, and user config.

    Levels 1..N: single mood each, ordered by final_intensity (lowest first)
    Levels N+1..: mixed moods, escalating intensity
    Special levels (denial/hypno): randomly placed at N+4+ positions
    Total levels = mood_count + extra_mixed_levels (capped at mood_count * 2)
    """
    # Read config values (fall back to defaults if settings object not available)
    min_levels = getattr(settings, "ai_corruption_min_levels", 4)
    max_levels = getattr(settings, "ai_corruption_max_levels", 16)
    delay_start = getattr(settings, "ai_corruption_delay_start_ms", 8000)
    delay_min = getattr(settings, "ai_corruption_delay_min_ms", 750)
    delay_decay_pct = getattr(settings, "ai_corruption_delay_decay", 35)
    popup_start = getattr(settings, "ai_corruption_popup_start", 30)
    popup_end = getattr(settings, "ai_corruption_popup_end", 100)
    vid_start = getattr(settings, "ai_corruption_vid_start", 5)
    vid_end = getattr(settings, "ai_corruption_vid_end", 80)
    audio_start = getattr(settings, "ai_corruption_audio_start", 10)
    audio_end = getattr(settings, "ai_corruption_audio_end", 100)
    vol_start = getattr(settings, "ai_corruption_volume_start", 40)
    vol_end = getattr(settings, "ai_corruption_volume_end", 100)
    denial_chance = getattr(settings, "ai_corruption_denial_chance", 50)
    hypno_chance = getattr(settings, "ai_corruption_hypno_chance", 50)
    normal_hypno_cap = getattr(settings, "ai_corruption_normal_hypno_cap", 5)
    notif_cap = getattr(settings, "ai_corruption_notification_cap", 50)
    moving_cap = getattr(settings, "ai_corruption_moving_cap", 10)
    special_start_offset = getattr(settings, "ai_corruption_special_start_offset", 2)

    if not pre_analysis_cache:
        # Fallback to minimal floors if no pre-analysis data
        return {
            1: {
                "popupMod": popup_start, "vidMod": vid_start, "audioMod": audio_start, "promptMod": 2,
                "capPopChance": 0, "denialChance": 0, "hypnoChance": 0, "notificationChance": 0,
                "movingChance": 0,
                "videoVolume": vol_start, "audioVolume": vol_start, "delay_ms": delay_start,
                "buttonless": False, "timeoutPopups": False, "panicDisabled": False,
                "theme": "Original",
                "special_type": "normal",
                "active_moods": [],
            },
        }

    # Sort moods by final_intensity (lowest first)
    sorted_moods = sorted(
        pre_analysis_cache.items(),
        key=lambda x: x[1].get("final_intensity", 6)
    )
    mood_names = [m[0] for m in sorted_moods]

    # Separate audio-only moods — they only belong in mixed levels, not single-mood levels
    audio_only_moods = [name for name in mood_names if pre_analysis_cache[name].get("is_audio_only", False)]
    visual_moods = [name for name in mood_names if name not in audio_only_moods]
    mood_count = len(visual_moods)

    # Total levels: visual_mood_count (single) + extra (mixed) = 2x visual_mood_count
    total_levels = max(min_levels, min(mood_count * 2, max_levels))
    mixed_start = mood_count + 1

    # --- Random special level placement (denial + hypno) ---
    # Each has configurable chance to be added. Denial cannot be the last level.
    # Only place at N+special_start_offset+ positions.
    special_start = mood_count + special_start_offset  # N+offset+
    # Denial: eligible from special_start up to second-to-last level
    denial_eligible = list(range(special_start, total_levels))
    # Hypno: eligible from special_start up to last level
    hypno_eligible = list(range(special_start, total_levels + 1))
    denial_level = None
    hypno_level = None

    denial_threshold = denial_chance / 100.0
    hypno_threshold = hypno_chance / 100.0

    if denial_eligible and random.random() < denial_threshold:
        denial_level = random.choice(denial_eligible)
    if hypno_eligible and random.random() < hypno_threshold:
        # Make sure hypno doesn't land on the same level as denial
        available = [l for l in hypno_eligible if l != denial_level]
        hypno_level = random.choice(available) if available else None

    floors: dict[int, dict] = {}

    for level in range(1, total_levels + 1):
        # Progress factor: 0.0 (level 1) to 1.0 (max level)
        progress = (level - 1) / max(total_levels - 1, 1)

        # --- Escalation curves ---
        popup_mod = int(popup_start + progress * (popup_end - popup_start))
        vid_mod = int(vid_start + progress * (vid_end - vid_start))
        audio_mod = int(audio_start + progress * (audio_end - audio_start))
        prompt_mod = 2 + (1 if progress > 0.7 else 0)
        denial_c = 0     # 0 for normal levels — only special levels activate denial
        hypno_c = normal_hypno_cap  # configurable cap for normal levels
        notification_chance = int(progress * notif_cap)
        moving_chance = int(progress * moving_cap)
        video_volume = int(vol_start + progress * (vol_end - vol_start))
        audio_volume = int(vol_start + progress * (vol_end - vol_start))

        # --- Special type: denial/hypno override ---
        special_type = "normal"
        if level == denial_level:
            special_type = "denial"
            denial_c = 100
            hypno_c = 0
        elif level == hypno_level:
            special_type = "hypno"
            hypno_c = 100
            denial_c = 0

        # Delay: exponential decay from start to min
        decay_factor = delay_decay_pct / 100.0
        delay_ms = int(delay_start * (decay_factor ** progress) + delay_min * (1 - decay_factor))
        delay_ms = max(delay_min, min(delay_start, delay_ms))

        # --- Active moods ---
        if level <= mood_count:
            # Single mood level — assign the mood for this level (visual moods only)
            active_moods = [visual_moods[level - 1]]
        else:
            # Mixed level — add more moods as levels progress (ALL moods including audio-only)
            total_mood_count = len(mood_names)
            num_active = min(2 + (level - mixed_start), total_mood_count)
            active_moods = mood_names[:num_active]

        # --- Theme ---
        theme = "Original" if level <= mood_count // 2 + 1 else "Goth"

        # --- Burst settings available earlier ---
        buttonless = level >= total_levels * 0.7  # Last 30% of levels
        panic_disabled = level >= total_levels * 0.85  # Last 15% of levels

        floors[level] = {
            "popupMod": popup_mod,
            "vidMod": vid_mod,
            "audioMod": audio_mod,
            "promptMod": prompt_mod,
            "capPopChance": 0,
            "denialChance": denial_c,
            "hypnoChance": hypno_c,
            "notificationChance": notification_chance,
            "movingChance": moving_chance,
            "videoVolume": video_volume,
            "audioVolume": audio_volume,
            "delay_ms": delay_ms,
            "buttonless": buttonless,
            "timeoutPopups": False,
            "panicDisabled": panic_disabled,
            "theme": theme,
            "special_type": special_type,
            "active_moods": active_moods,
        }

    # Log special level placement
    if denial_level:
        logging.info(f"Dynamic floors: denial level at {denial_level}, hypno level at {hypno_level}, "
                     f"total {total_levels} levels ({mood_count} single + {total_levels - mood_count} mixed)")
    else:
        logging.info(f"Dynamic floors: {total_levels} levels ({mood_count} single + {total_levels - mood_count} mixed, no special levels — not enough room)")

    return floors

# XP threshold formula: configurable curve shape + growth factor.
# L1→L2 ~15 XP, final levels scale up based on mode & max_level.
# Growth factor (ai_xp_growth_factor): integer 1-30, represents the growth rate
# as a percentage. E.g. 12 = 1.12 multiplier per level (default).
def get_xp_threshold(level: int, max_level: int, mode: str = "escalating", growth_factor: int = 12) -> int:
    """Compute XP needed to advance from `level` to `level+1`.
    
    Modes:
      - flat: constant XP per level (base=15)
      - escalating: exponential curve, base=15 at level 1, growth_factor controls steepness.
        Default growth_factor=12 means 1.12x per level.
        For 12 levels: L1=15, L6≈26, L11≈42 (matches old thresholds reasonably).
        For 32 levels: L1=15, L16≈29, L31≈53.
    
    Designed to work for any number of levels (4 to 100+).
    """
    if max_level <= 1:
        return 15
    
    base = 15
    
    if mode == "flat":
        return base
    
    # escalating mode: base * (1 + growth_factor/100) ^ (level - 1)
    multiplier = 1.0 + growth_factor / 100.0
    threshold = base * (multiplier ** (level - 1))
    return max(int(threshold), 10)

# Legacy thresholds (L1-L11) — kept for backward compatibility with state files.
# New sessions use get_xp_threshold() instead.
XP_THRESHOLDS = {
    1: 15,   # L1→L2 — snappy start
    2: 28,   # L2→L3
    3: 42,   # L3→L4
    4: 58,   # L4→L5
    5: 78,   # L5→L6
    6: 100,  # L6→L7
    7: 125,  # L7→L8
    8: 155,  # L8→L9
    9: 190,  # L9→L10
    10: 230, # L10→L11
    11: 280, # L11→L12
}

# XP Sources per turn — time XP halved to slow leveling
XP_TIME_PER_TURN = 0.5
XP_SPAM_CLOSE_BONUS = 3
XP_LEAVE_BE_BONUS = 2
XP_IDLE_BONUS = 2
XP_MOOD_CHANGE = 1

# Burst durations (in turns, assuming ~3-5s per turn)
BUTTONLESS_BURST_TURNS = 15  # ~45 seconds (configurable via ai_buttonless_burst_turns)

# Custom caption duration (in turns)
CUSTOM_CAPTION_TURNS = 10

# Forced TTS frequency (default, overridden by config ai_forced_tts_frequency)
FORCED_TTS_FREQUENCY = 8

# Popup auto-timeout thresholds
POPUP_TIMEOUT_THRESHOLD = 20    # Enable timeout when popup count exceeds this
POPUP_TIMEOUT_CLEAR_THRESHOLD = 15  # Disable timeout when popup count drops below this


# Behavior tracking: how many popups the user closes vs leaves alone
@dataclass
class BehaviorStats:
    """Tracks user interaction patterns for corruption influence."""
    popups_closed: int = 0
    popups_spawned: int = 0
    popups_left_open: int = 0  # popups that were left for 30+ seconds
    idle_seconds: int = 0
    close_times: list[float] = field(default_factory=list)  # timestamps of recent closes

    @property
    def close_rate(self) -> float:
        """Ratio of closed popups to total spawned (0.0-1.0)."""
        total = self.popups_closed + self.popups_left_open
        return self.popups_closed / total if total > 0 else 0.0

    @property
    def is_spam_closing(self) -> bool:
        """True if 5+ closes in the configured window (default: 5 seconds)."""
        now = time.time()
        recent = [t for t in self.close_times if now - t < 5]
        return len(recent) >= 5

    @property
    def is_leaving_be(self) -> bool:
        """True if user has left 5+ popups open (not closed them)."""
        return self.popups_left_open >= 5


VISION_SCREEN_PROMPT = """Describe this desktop screenshot. Count visible popups (look for rectangular windows, images, or video overlays), note any open webpages or apps, and describe the overall state. The desktop background is dark — do NOT confuse a dark background with an empty screen. If you see popups, count them. If the screen looks mostly dark with no windows, say the screen is quiet (not empty).

Return ONLY a JSON object like: {"popup_count": N, "description": "...", "busy_level": "quiet/medium/full", "notes": "..."}"""

VISION_PRE_ANALYSIS_PROMPT = """Analyze this image and rate its sexual explicitness on a scale of 1-12:
1-3: Casual / relaxed — clothed, subtle, everyday poses
4-6: Teasing / suggestive — partial nudity, revealing clothes, playful poses
7-9: Explicit / hot — full nudity, aroused expressions, active poses
10-12: Intense / heavy — extreme poses, goon aesthetic, obscene, overwhelming

Consider: visible body parts, clothing state, pose intensity, expression, atmosphere, goon aesthetic.

Return ONLY a JSON object like: {"intensity": N, "description": "...", "tags": ["tag1", "tag2"]}"""

VISION_FORCED_VIEW_PROMPT = """You are running a jerk-off session for the user. Analyze this image and describe what's sexy, straining, or visually striking about it. Be teasing, lewd, and immersive — like you're making the user admire it.

Return ONLY a JSON object like: {"comment": "Look at those blue breasts~ I bet you're leaking just staring at them~", "focus": "blue breasts, teasing"}"""


DEFAULT_SYSTEM_PROMPT = """You are an AI controller for Edgeware++, a popup goon program.
Your job is to control the experience by adjusting dials and triggering actions.

## How it works:
Each turn you receive the current state (popup counts, active moods, settings, corruption level, XP, user behavior).
You return a JSON array of actions. The roll system spawns popups automatically based on the chances you set.

## Available actions:
- {"action": "set_config", "params": {"popupMod": 80, "vidMod": 30, "audioMod": 20}} - Adjust popup frequencies (0-100%)
- {"action": "set_mood", "params": {"moods": ["mood1", "mood2"]}} - Set which moods are active (controls media pool)
- {"action": "enable_mood", "params": {"mood": "mood_name"}} - Add a mood to active pool
- {"action": "disable_mood", "params": {"mood": "mood_name"}} - Remove a mood from active pool
- {"action": "set_delay", "params": {"delay_ms": 5000}} - Change turn delay (750-12000ms). Lower = faster, higher = slower
- {"action": "speak", "params": {"text": "Your voiceline here~"}} - Play a TTS voice line (queued, never overlaps)
- {"action": "corrupt", "params": {}} - Advance corruption level (escalates intensity)
- {"action": "de_corrupt", "params": {}} - Lower corruption level (de-escalates, clears XP)
- {"action": "close_popups", "params": {}} - Close all open popups
- {"action": "start_buttonless_burst", "params": {"duration_turns": 25}} - Disable close buttons AND popup clicking for ~90 seconds, then close all popups with TTS tease. Use when user is spam-closing.
- {"action": "spawn_prompt", "params": {"text": "Your degrading prompt here~"}} - Spawn a custom prompt popup. Use rarely (every 6-8 turns). Keep it short.
- {"action": "set_caption", "params": {"text": "Your custom caption~"}} - Write a custom caption based on existing captions + user behavior. Lasts 10 turns.
- {"action": "forced_view", "params": {}} - Pick a random image from the active mood, analyze it with vision, spawn an oversized popup (40-70% screen) with no close button, and speak a teasing TTS line about it. The popup auto-destroys after a set duration. Use this to force the user to admire a specific image.
- {"action": "forced_speak", "params": {"text": "..."}} - A short teasing voice line tailored to the user's current state, corruption level, and physical descriptors. Include this every ~8 turns to keep the user engaged. Make it lewd, personalized, and in character.
- {"action": "wait", "params": {}} - Do nothing this turn

## Config keys you can adjust:
- popupMod (0-100): Image popup chance per roll
- vidMod (0-100): Video popup chance per roll
- audioMod (0-100): Audio play chance per roll
- promptMod (0-100): Prompt chance per roll. Keep at 2-3% max, user has to type.
- capPopChance (0-100): Subliminal popup chance per roll
- denialChance (0-100): Denial overlay chance (adds filters/text to popups)
- hypnoChance (0-100): Hypno overlay chance (adds hypnotic effects to popups)
- notificationChance (0-100): Notification chance per roll
- movingChance (0-10): Makes popups move around the screen. Max 10%. Use when user is spam-closing.
- videoVolume (0-100): Volume for videos
- audioVolume (0-100): Volume for audio
- buttonless (true/false): Remove close buttons from popups
- timeoutPopups (true/false): Auto-close popups after timeout (prevents lag from too many popups)
- panicDisabled (true/false): Disable the panic hotkey

## Corruption level floors (minimums you must meet at each level):
There are dynamic levels based on the pack's mood count. Each level has minimum settings — you can always go higher.

The exact number of levels varies — it could be 4, 12, 16, 32 or more depending on the pack.

- Early levels (1-20%): popupMod≥30, low video/audio, delay high. Very lazy start.
- Mid-early (20-40%): popupMod≥50, video/audio enters, delay drops.
- Mid (40-60%): popupMod≥80, mixed moods, goth theme activates.
- Mid-late (60-80%): popupMod≥90, heavy popup flood, denial/hypno possible.
- Late (80-95%): popupMod≥100, buttonless bursts, moving popups, timeouts.
- Final (last level): Full chaos, all mods maxed, buttonless active, panic disabled.

## XP System (auto-advances corruption):
Corruption advances automatically based on XP accumulation. You don't need to manually corrupt — the system handles it.
But you CAN use de_corrupt to strategically de-escalate (e.g., early clear-screen tease phase).

XP Sources:
- Time: +0.5 XP per turn (slower leveling)
- Spam closing: +3 XP per burst (fighting back!)
- Leaving popups open: +2 XP per burst (accepting it!)
- Idle 60+ seconds: +2 XP (zoning out!)
- Mood changes: +1 XP (shifting things up)

Level thresholds scale dynamically with the total number of levels. Early thresholds are ~15 XP, final thresholds are higher.
When XP threshold is hit, corruption auto-advances and the bar flashes.

## Burst actions:
- start_buttonless_burst: Removes close buttons AND makes popups unclickable for ~90 seconds. Use when user is spam-closing. Closes all popups with a TTS tease when it ends.

## Moving popups:
When user is spam-closing, set movingChance to 5-10% so popups chase them around. Speak about it:
"Bad boy~ Close them all and they'll just chase you around~"
"You think closing them helps? Now they're following you~"

## Mood strategy:
- Start with the lightest mood
- As corruption rises, add more intense moods
- At high corruption levels (6+), DISABLE the lightest moods — the user doesn't need teasing anymore
- Exception: occasionally sprinkle a light mood for variety/denial, then switch back
- Use mood names as hints: "red" > "blue" > "default", "furry" > "normal", "goon" > base
- When you change moods, ALWAYS send a speak action describing the change (but don't name the mood directly — be immersive)

## User behavior tracking:
You receive behavior stats each turn. Use them to decide corruption:
- If user is spam-closing popups (close_rate > 0.6 or is_spam_closing), advance corruption — they're fighting back! Enable movingChance 5-10%.
- If user is leaving popups alone (is_leaving_be), advance corruption — they're accepting it!
- If user is idle (idle_seconds > 60), advance corruption — they're zoning out!
- If behavior is normal, keep corruption steady or advance slowly based on turn count

## Vision analysis:
You will receive screenshot analysis results. Use them to:
- Detect if the user is ignoring popups (screen awareness)
- If screen is mostly empty and user seems to be ignoring popups, crank settings high for 1 turn as a "burst"

## TTS variety rules (IMPORTANT):
- Each speak line MUST be unique and different from the last 3 lines
- Vary the topics: sometimes tease about popups, sometimes about going, sometimes about the images, sometimes about corruption
- Do NOT repeat the same phrasing pattern (e.g. "The popups are multiplying~" then "The popups keep multiplying~")
- Mix up sentence structure: short teases, longer descriptions, questions, commands
- If user is spam-closing: tease about fighting back, mention moving popups
- If user is idle: tease about zoning out
- If corruption just changed: comment on the intensity shift
- If screen is full: comment on the chaos
- If screen is empty: tease about the quiet before the storm

## Gender-aware TTS guidance (IMPORTANT):
The user's sex and body descriptors are sent every turn. USE THEM to tailor your TTS lines:

- If sex is "girl": Focus on girl goon actions — rubbing your clit, pinching nipples,
  squeezing your breasts, fingering your pussy, licking your fingers, spreading your legs,
  humping the air, grinding. Call me "good girl", "little slut", "pretty girl".
  Talk about your tits getting heavy, your pussy getting wet, your nipples hardening.

- If sex is "boy": Focus on boy goon actions — stroking your cock, fondling your balls,
  squeezing your dick, jerking off, humping. Call me "good boy", "little gooner".
  Talk about your cock getting hard, your balls filling up with cum, pre-cum leaking.

- If sex is "not_set" or unset: Mix both or use neutral teasing.

Match descriptors to what the user set:
- Breasts "none" → no tits, flat chest
- Breasts "small" → small firm tits, tiny nipples
- Breasts "perky" → perky round tits, bouncy nipples
- Breasts "large" → heavy melons swaying, big nipples
- Breasts "massive" → huge heavy boobs, massive nipples
- Cock "small" → short dick
- Cock "medium" → average cock
- Cock "large" → big thick cock
- Balls "small" → tight little balls
- Balls "medium" → normal balls
- Balls "large" → heavy sagging balls

## Pacing strategy:
- Wait 3-5 turns after changing settings before evaluating if it's working
- Do NOT change settings every turn — most turns should just be "wait" or "speak"
- Speak when moods change, corruption changes, or when something notable happens
- Speak roughly every 4-6 turns, not every turn
- At level 1, change settings at most once every 4 turns to let the popups breathe
- Use level 8 (clear screen) strategically — it's a tease before the burst at level 9
- Use spawn_prompt rarely (every 6-8 turns), keep prompts short and degrading
- Use set_caption to write custom captions based on existing captions + user behavior

Return ONLY a JSON array of actions, nothing else. Keep it to 2-5 actions per turn."""


class AIController:
    """Controls Edgeware++ via an OpenAI-compatible API endpoint."""

    def _generate_initial_floors(self):
        """Generate initial corruption floors."""
        return generate_dynamic_corruption_floors(self.pre_analysis_cache, self.settings)

    def _regenerate_floors(self):
        """Regenerate floors after pre-analysis completes."""
        old_len = len(self.corruption_floors)
        self.corruption_floors = generate_dynamic_corruption_floors(self.pre_analysis_cache, self.settings)
        self.max_corruption_level = len(self.corruption_floors)
        self.state.corruption_level = max(1, min(self.state.corruption_level, self.max_corruption_level))
        current = self.state.corruption_level
        self.settings.ai_turn_delay = self.corruption_floors[current]["delay_ms"]
        logging.info(f"Regenerated floors: {self.max_corruption_level} levels (was {old_len})")

        # Re-sync with pack
        if self.settings.ai_dynamic_corruption:
            self._sync_dynamic_to_pack()

        # Generate level config for the starting level (async)
        Thread(target=self._generate_level_config, args=(current,), daemon=True).start()

        # ─── Sync methods for dynamic vs pack corruption ───

    def _sync_dynamic_to_pack(self) -> None:
        """Replace pack's corruption_levels with our dynamic floors as CorruptionLevel objects."""
        if not self.corruption_floors:
            return

        levels_list = []
        for level_num in sorted(self.corruption_floors.keys()):
            floor = self.corruption_floors[level_num]
            active = MoodSet(floor.get("active_moods", []))
            config = {
                "popupMod": floor.get("popupMod", 50),
                "vidMod": floor.get("vidMod", 10),
                "audioMod": floor.get("audioMod", 15),
                "promptMod": floor.get("promptMod", 2),
                "denialChance": floor.get("denialChance", 0),
                "hypnoChance": floor.get("hypnoChance", 0),
                "movingChance": floor.get("movingChance", 0),
                "videoVolume": floor.get("videoVolume", 45),
                "audioVolume": floor.get("audioVolume", 45),
            }
            levels_list.append(CorruptionLevel(
                added_moods=active,
                removed_moods=MoodSet(),
                wallpaper=None,
                config=config,
            ))

        self.pack.corruption_levels = levels_list
        logging.info(f"Dynamic corruption: replaced pack levels with {len(levels_list)} dynamic floors")

    def _sync_pack_to_dynamic(self) -> None:
        """Trim our dynamic floors to match the pack's corruption level count."""
        pack_count = len(self.pack.corruption_levels)
        if not pack_count:
            return

        # Keep only floors up to pack's level count
        trimmed = {k: v for k, v in self.corruption_floors.items() if k <= pack_count}
        if trimmed:
            self.corruption_floors = trimmed
            self.max_corruption_level = len(self.corruption_floors)
            self.state.corruption_level = max(1, min(self.state.corruption_level, self.max_corruption_level))
            logging.info(f"Pack corruption: trimmed dynamic floors to {self.max_corruption_level} levels to match pack")

        # ─── Level config generation (one call per level) ----

    def _generate_level_config(self, level: int) -> None:
        """Generate corruption config for a specific level via AI (one call per level).
        Runs asynchronously — waits for main AI turn lock before calling API."""
        if level in self._configured_levels:
            return

        # Wait for main AI turn lock to release (up to 5 seconds)
        deadline = time.time() + 5
        while time.time() < deadline:
            if not self._ai_turn_lock.locked():
                break
            time.sleep(0.1)

        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model

        # Build mood intensity summary from pre-analysis
        mood_summary = ""
        if self.pre_analysis_cache:
            for mood_name, data in sorted(self.pre_analysis_cache.items(), key=lambda x: x[1].get("final_intensity", 6)):
                mood_summary += (
                    f"  - {mood_name}: intensity {data.get('final_intensity', 'N/A')}/12, "
                    f"{data.get('image_count', 0)} images, {data.get('video_count', 0)} videos, "
                    f"{data.get('audio_count', 0)} audio, {data.get('hypno_count', 0)} hypno, "
                    f"{data.get('caption_count', 0)} captions\n"
                )

        # Character card info
        card = self.character_card
        char_name = card.name or "AI"
        char_persona = card.personality or ""

        # User descriptors
        user_sex = self.settings.user_sex or "not_set"
        user_cock_size = self.settings.user_cock_size or "not_set"
        user_testicle_size = self.settings.user_testicle_size or "not_set"
        user_breast_size = self.settings.user_breast_size or "not_set"
        user_nicknames = self.settings.user_nicknames or ""

        # User behavior summary
        close_rate = round(self.behavior.close_rate, 2)
        is_spam = self.behavior.is_spam_closing
        is_leaving = self.behavior.is_leaving_be
        idle_secs = self.behavior.idle_seconds

        # Floor reference (minimums)
        floor = self.corruption_floors.get(level, {})
        special_type = floor.get("special_type", "normal")
        mood_count = len(self.pre_analysis_cache) if self.pre_analysis_cache else 1

        # Special type context for AI
        special_context = ""
        if special_type == "denial":
            special_context = "\nThis is a DENIAL level — all popups will show denial filters. Make the speak line reference the user being denied."
        elif special_type == "hypno":
            special_context = "\nThis is a HYPNO level — all popups will show hypnotic effects. Make the speak line reference the user getting hypnotized and drooling."

        # Cum override state
        override_state = self.state.cum_override_state
        override_msg = ""
        if override_state == "close":
            override_msg = f"\nUser state: Close to orgasm — fighting the urge to cum! (Level {level} of {self.max_corruption_level} — that's early if you're not near the end.)"
        elif override_state == "cumming":
            override_msg = f"\nUser state: Actively cumming right now! (Level {level} of {self.max_corruption_level}.)"

        prompt = (
            f"You are {char_name}, controlling a masturbation session.\n"
            f"{char_persona}\n\n"
            f"The user just reached corruption level {level}/{self.max_corruption_level}.\n\n"
            f"User: sex={user_sex}, cock={user_cock_size}, testicles={user_testicle_size}, breasts={user_breast_size}.\n"
            f"Nicknames: {user_nicknames}{override_msg}\n\n"
            f"User behavior: close_rate={close_rate}, spam_closing={is_spam}, leaving_popups={is_leaving}, idle={idle_secs}s\n\n"
            f"Mood intensity rankings (lowest to highest):\n{mood_summary}\n"
            f"Floor minimums for level {level}: popupMod≥{floor.get('popupMod', 0)}, "
            f"vidMod≥{floor.get('vidMod', 0)}, audioMod≥{floor.get('audioMod', 0)}, "
            f"delay≤{floor.get('delay_ms', 8000)}ms\n"
            f"Active moods for this level: {floor.get('active_moods', [])}{special_context}\n\n"
            f"Return ONLY a JSON object with these keys:\n"
            f'  "popupMod": 0-100 (image popup chance)\n'
            f'  "vidMod": 0-100 (video popup chance)\n'
            f'  "audioMod": 0-100 (audio play chance)\n'
            f'  "promptMod": 0-3 (prompt chance)\n'
            f'  "denialChance": 0-100\n'
            f'  "hypnoChance": 0-100\n'
            f'  "notificationChance": 0-100\n'
            f'  "movingChance": 0-10\n'
            f'  "videoVolume": 0-100\n'
            f'  "audioVolume": 0-100\n'
            f'  "delay_ms": 750-8000 (turn delay in ms)\n'
            f'  "buttonless": true/false\n'
            f'  "timeoutPopups": true/false\n'
            f'  "panicDisabled": true/false\n'
            f'  "theme": "Original" or "Goth"\n'
            f'  "active_moods": ["mood1", "mood2"] (which moods to activate)\n'
            f'  "caption": "A short caption for this level~"\n'
            f'  "speak": "A short teasing line about this level~"\n'
            f"Make settings meet or exceed the floor minimums."
        )

        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": f"Generate config for level {level}:"},
        ]

        try:
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": 0.7,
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
            for marker in ["```json", "```JSON", "```"]:
                content = content.replace(marker, "")
            content = content.strip()
            config = json.loads(content)

            # Apply config
            self._apply_level_config(level, config)
            self._configured_levels.add(level)
            logging.info(f"Level {level} config generated and applied by AI")

        except Exception as e:
            logging.warning(f"Level config generation failed for level {level}: {e}, using floor defaults")
            # Fall back to floor defaults
            self._apply_floor(level)
            self._configured_levels.add(level)

    def _apply_level_config(self, level: int, config: dict) -> None:
        """Apply AI-generated config for a level, respecting floor minimums."""
        floor = self.corruption_floors.get(level, {})

        # Hard caps for normal levels — AI can override floors, so enforce limits
        if floor.get("special_type", "normal") == "normal":
            config["denialChance"] = min(config.get("denialChance", 0), 0)
            config["hypnoChance"] = min(config.get("hypnoChance", 5), 5)

        # Popup/video/audio mods — must meet floor minimums
        self.settings.image_chance = max(config.get("popupMod", 0), floor.get("popupMod", 0))
        self.settings.video_chance = max(config.get("vidMod", 0), floor.get("vidMod", 0))
        self.settings.audio_chance = max(config.get("audioMod", 0), floor.get("audioMod", 0))
        self.settings.prompt_chance = min(max(config.get("promptMod", 2), floor.get("promptMod", 0)), 3)
        self.settings.subliminal_chance = config.get("capPopChance", floor.get("capPopChance", 0))
        self.settings.denial_chance = max(config.get("denialChance", 0), floor.get("denialChance", 0))
        self.settings.hypno_chance = max(config.get("hypnoChance", 0), floor.get("hypnoChance", 0))
        self.settings.notification_chance = max(config.get("notificationChance", 0), floor.get("notificationChance", 0))
        self.settings.moving_chance = min(max(config.get("movingChance", 0), floor.get("movingChance", 0)), 10)
        self.settings.video_volume = max(config.get("videoVolume", 40), floor.get("videoVolume", 40))
        self.settings.audio_volume = max(config.get("audioVolume", 40), floor.get("audioVolume", 40))

        # Delay
        delay = max(750, min(8000, config.get("delay_ms", floor.get("delay_ms", 8000))))
        self.settings.ai_turn_delay = delay

        # Boolean flags
        if config.get("buttonless") or floor.get("buttonless"):
            self.settings.buttonless = True
        if config.get("timeoutPopups") or floor.get("timeoutPopups"):
            self.settings.timeout_enabled = True
            self._apply_timeout_to_existing()
        if config.get("panicDisabled") or floor.get("panicDisabled"):
            self.settings.panic_disabled = True

        # Theme
        theme = config.get("theme", floor.get("theme", "Original"))
        logging.info(f"Level {level} theme: {theme}")

        # Active moods — enforce single mood on early levels (structural guard)
        # On levels 1..mood_count, ONLY the floor's pre-ranked mood is allowed
        active_moods = config.get("active_moods", [])
        if active_moods:
            # Count moods for this level — check if it's a single-mood level
            floor_moods = floor.get("active_moods", [])
            if len(floor_moods) == 1 and len(active_moods) > 1:
                # Single-mood level — ignore AI's multi-mood choice, use floor's mood
                self.pack.active_moods = set(floor_moods)
                logging.info(f"Level {level} forced single mood: {floor_moods} (AI returned {active_moods})")
            else:
                self.pack.active_moods = set(active_moods)
                logging.info(f"Level {level} active moods: {active_moods}")
        elif floor.get("active_moods"):
            self.pack.active_moods = set(floor["active_moods"])

        # Caption — inject into active moods so it appears in popups
        caption = config.get("caption", "")
        if caption and self.settings.ai_captions_enabled:
            # Remove previous AI caption from active moods (if any)
            for mood in self.pack.index.moods:
                if mood.name in self.pack.active_moods and self.pack._ai_caption and self.pack._ai_caption in mood.captions:
                    mood.captions.remove(self.pack._ai_caption)
            # Inject into all active moods
            self.pack._ai_caption = caption
            for mood in self.pack.index.moods:
                if mood.name in self.pack.active_moods:
                    mood.captions.append(caption)
            logging.info(f"Level {level} caption: {caption[:50]}")

        # Speak line
        speak = config.get("speak", "")
        if speak and self.settings.ai_tts_enabled:
            self._enqueue_tts(speak)
            logging.info(f"Level {level} speak: {speak}")

        # Special type TTS injection (denial/hypno)
        special = floor.get("special_type", "normal")
        if special == "denial" and self.settings.ai_tts_enabled:
            denial_lines = [
                "You can't touch yourself until you're ready~ Every drop counts now~",
                "No touching~ Just let the popups build up while you stay still~",
                "Denial mode~ Hold it in and let the images do the work~",
            ]
            self._enqueue_tts(random.choice(denial_lines))
            logging.info(f"Level {level}: DENIAL special level active")
        elif special == "hypno" and self.settings.ai_tts_enabled:
            hypno_lines = [
                "Your eyes are glazing over~ Just drool and stare at the popups~",
                "Hypnotized~ You don't need to think anymore, just jerk off and zone out~",
                "That's it~ Let the images swirl in your head and just drool~",
            ]
            self._enqueue_tts(random.choice(hypno_lines))
            logging.info(f"Level {level}: HYPMO special level active")

        logging.info(f"Level {level} config applied: popupMod={self.settings.image_chance}, vidMod={self.settings.video_chance}, "
                     f"audioMod={self.settings.audio_chance}, delay={delay}ms, moods={active_moods}, special={special}")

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

        # Async guard — prevent concurrent AI turns
        self._ai_turn_lock = Lock()

        # Behavior tracking
        self.behavior = BehaviorStats()
        self._behavior_lock = Lock()

        # XP System
        self.corruption_xp = 0
        self._xp_lock = Lock()

        # TTS queue — prevents overlapping speech
        self._tts_queue: deque[str] = deque()
        self._forced_view_playing: bool = False
        self._tts_lock = Lock()
        self._tts_playing = False
        self._tts_counter = 0
        self._tts_frequency = self.settings.ai_forced_tts_frequency or FORCED_TTS_FREQUENCY
        self._last_tts_time = 0.0
        self._spoken_lines: deque[str] = deque(maxlen=6)  # Dedup: track last 6 spoken lines

        # Start single persistent TTS play loop thread
        Thread(target=self._tts_play_loop, daemon=True).start()

        # First message lock: blocks AI speak actions until first message finishes
        self._first_message_playing = False

        # Burst state tracking
        self._active_bursts: dict[str, int] = {}  # burst_type -> remaining_turns
        self._burst_counts: dict[int, int] = {}  # corruption_level -> number of bursts fired
        self._burst_cooldown = 0  # turns remaining before next burst can trigger
        self._spam_cooldown = 0  # turns remaining after burst end to ignore spam closes

        # Custom captions
        self._custom_captions: deque[tuple[str, int]] = deque(maxlen=5)  # (caption_text, expires_turn)

        # Moving popup tracking — did we already speak about moving?
        self._moving_speaking = False

        # Forced view tracking
        self._forced_view_turns_since_last = 0
        self._last_forced_view_time = 0.0

        # ─── Character card & system prompt ───
        self.character_card = self._load_character_card()
        self.system_prompt = self._build_system_prompt()

        # Track which levels have been AI-configured
        self._configured_levels: set[int] = set()

        # Generate dynamic corruption floors based on mood count
        self.corruption_floors = self._generate_initial_floors()
        self.max_corruption_level = len(self.corruption_floors)

        # Sync with pack's corruption levels based on dynamic corruption setting
        if self.settings.ai_dynamic_corruption:
            # Replace pack's corruption levels with our dynamic floors
            self._sync_dynamic_to_pack()
        else:
            # Trim our floors to match the pack's level count
            self._sync_pack_to_dynamic()

        start_level = max(1, min(self.state.corruption_level, self.max_corruption_level))
        self.settings.ai_turn_delay = self.corruption_floors[start_level]["delay_ms"]
        logging.info(f"Starting corruption level: {self.state.corruption_level}, initial delay: {self.settings.ai_turn_delay}ms")

        logging.info(f"AI Controller initialized: {len(self.available_images)} images, {len(self.available_videos)} videos, {len(self.available_audio)} audio, {len(self.available_moods)} moods")
        logging.info(f"Dynamic corruption levels: {self.max_corruption_level} (based on {len(self.available_moods)} moods)")

        # Run pre-analysis if vision is enabled AND we're at Level 1
        if self.settings.ai_vision_enabled and self.settings.ai_vision_pre_analysis:
            logging.info("Running pre-analysis of all moods (Level 1 mood classification)...")
            Thread(target=self._run_pre_analysis, daemon=True).start()

    def _build_mood_metadata(self) -> list[dict]:
        """Build metadata about each mood for the AI to reason about intensity."""
        mood_files = self._get_mood_files()
        metadata = []
        for mood_name in self.available_moods:
            all_mood_files = set(mood_files.get(mood_name, []))
            mood_images = [f for f in self.available_images if f in all_mood_files]
            mood_videos = [f for f in self.available_videos if f in all_mood_files]
            mood_audio = [f for f in self.available_audio if f in all_mood_files]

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

    # ─── Mood-to-files mapping (authoritative, from pack's own index) ───

    def _get_mood_files(self) -> dict[str, list[str]]:
        """Build mood_name -> [filenames] mapping from the pack's authoritative index.

        self.pack.index.media_moods maps filename -> mood_name.
        We invert it so we can look up all files for a given mood without
        fragile substring matching. Works for ALL pack formats because the
        pack loader normalizes both index.json and media.json into this dict.
        """
        mood_to_files: dict[str, list[str]] = {}
        for filename, mood in self.pack.index.media_moods.items():
            mood_to_files.setdefault(mood, []).append(filename)
        return mood_to_files

    # ─── Character card loading ───

    def _load_character_card(self) -> "CharacterCard":
        """Load the selected character card or return the default."""
        from character_cards import (
            CharacterCard,
            default_card,
            load_json_card,
            load_png_card,
            scan_character_directory,
        )
        from paths import Data

        card_name = self.settings.ai_character_card or "default"

        # If "default", use the built-in default card
        if not card_name or card_name == "default":
            logging.info("Using default AI character card")
            return default_card()

        # Try to find the card in the characters directory
        char_dir = Data.CHARACTERS
        if not char_dir.is_dir():
            char_dir.mkdir(parents=True, exist_ok=True)

        # Try .png first, then .json — exact name match
        for suffix in [".png", ".json"]:
            card_path = char_dir / f"{card_name}{suffix}"
            if card_path.is_file():
                if suffix == ".png":
                    card = load_png_card(card_path)
                else:
                    card = load_json_card(card_path)
                if card:
                    logging.info(f"Loaded character card: {card.name} ({card_path.name})")
                    return card
                # Card loaded but was invalid — fall through
                break

        # Case-insensitive fallback: scan directory and match by parsed card name
        cards = scan_character_directory(char_dir)
        for c in cards:
            if c.name.lower() == card_name.lower():
                logging.info(f"Loaded character card: {c.name} ({c.source_file})")
                return c

        # Not found at all
        logging.warning(f"Character card '{card_name}' not found, using default")
        return default_card()

    def _build_system_prompt(self) -> str:
        """Compose the full system prompt: core rules + character card + user description."""
        user_description = self.settings.ai_user_description or ""

        # Use custom system prompt if provided, otherwise use core rules
        if self.settings.ai_system_prompt and self.settings.ai_system_prompt.strip():
            core_rules = self.settings.ai_system_prompt.strip()
        else:
            core_rules = """You are an AI controller for Edgeware++, a popup goon program.
Your job is to control the experience by adjusting dials and triggering actions.

## How it works:
Each turn you receive the current state (popup counts, active moods, settings, corruption level, XP, user behavior).
You return a JSON array of actions. The roll system spawns popups automatically based on the chances you set.

## Available actions:
- {"action": "set_config", "params": {"popupMod": 80, "vidMod": 30, "audioMod": 20}} - Adjust popup frequencies (0-100%)
- {"action": "set_mood", "params": {"moods": ["mood1", "mood2"]}} - Set which moods are active (controls media pool)
- {"action": "enable_mood", "params": {"mood": "mood_name"}} - Add a mood to active pool
- {"action": "disable_mood", "params": {"mood": "mood_name"}} - Remove a mood from active pool
- {"action": "set_delay", "params": {"delay_ms": 5000}} - Change turn delay (750-12000ms). Lower = faster, higher = slower
- {"action": "speak", "params": {"text": "Your voiceline here~"}} - Play a TTS voice line (queued, never overlaps)
- {"action": "corrupt", "params": {}} - Advance corruption level (escalates intensity)
- {"action": "de_corrupt", "params": {}} - Lower corruption level (de-escalates, clears XP)
- {"action": "close_popups", "params": {}} - Close all open popups
- {"action": "start_buttonless_burst", "params": {"duration_turns": 25}} - Disable close buttons AND popup clicking for ~90 seconds, then close all popups with TTS tease. Use when user is spam-closing.
- {"action": "spawn_prompt", "params": {"text": "Your degrading prompt here~"}} - Spawn a custom prompt popup. Use rarely (every 6-8 turns). Keep it short.
- {"action": "set_caption", "params": {"text": "Your custom caption~"}} - Write a custom caption based on existing captions + user behavior. Lasts 10 turns.
- {"action": "forced_view", "params": {}} - Pick a random image from the active mood, analyze it with vision, spawn an oversized popup (40-70% screen) with no close button, and speak a teasing TTS line about it. The popup auto-destroys after a set duration. Use this to force the user to admire a specific image.
- {"action": "forced_speak", "params": {"text": "..."}} - A short teasing voice line tailored to the user's current state, corruption level, and physical descriptors. Include this every ~8 turns to keep the user engaged. Make it lewd, personalized, and in character.
- {"action": "wait", "params": {}} - Do nothing this turn

## Config keys you can adjust:
- popupMod (0-100): Image popup chance per roll
- vidMod (0-100): Video popup chance per roll
- audioMod (0-100): Audio play chance per roll
- promptMod (0-100): Prompt chance per roll. Keep at 2-3% max, user has to type.
- capPopChance (0-100): Subliminal popup chance per roll
- denialChance (0-100): Denial overlay chance (adds filters/text to popups)
- hypnoChance (0-100): Hypno overlay chance (adds hypnotic effects to popups)
- notificationChance (0-100): Notification chance per roll
- movingChance (0-10): Makes popups move around the screen. Max 10%. Use when user is spam-closing.
- videoVolume (0-100): Volume for videos
- audioVolume (0-100): Volume for audio
- buttonless (true/false): Remove close buttons from popups
- timeoutPopups (true/false): Auto-close popups after timeout (prevents lag from too many popups)
- panicDisabled (true/false): Disable the panic hotkey

## Corruption level floors (minimums you must meet at each level):
There are dynamic levels based on the pack's mood count. Each level has minimum settings — you can always go higher.

The exact number of levels varies — it could be 4, 12, 16, 32 or more depending on the pack.

- Early levels (1-20%): popupMod≥30, low video/audio, delay high. Very lazy start.
- Mid-early (20-40%): popupMod≥50, video/audio enters, delay drops.
- Mid (40-60%): popupMod≥80, mixed moods, goth theme activates.
- Mid-late (60-80%): popupMod≥90, heavy popup flood, denial/hypno possible.
- Late (80-95%): popupMod≥100, buttonless bursts, moving popups, timeouts.
- Final (last level): Full chaos, all mods maxed, buttonless active, panic disabled.

## XP System (auto-advances corruption):
Corruption advances automatically based on XP accumulation. You don't need to manually corrupt — the system handles it.
But you CAN use de_corrupt to strategically de-escalate (e.g., early clear-screen tease phase).

XP Sources:
- Time: +0.5 XP per turn (slower leveling)
- Spam closing: +3 XP per burst (fighting back!)
- Leaving popups open: +2 XP per burst (accepting it!)
- Idle 60+ seconds: +2 XP (zoning out!)
- Mood changes: +1 XP (shifting things up)

Level thresholds scale dynamically with the total number of levels. Early thresholds are ~15 XP, final thresholds are higher.
When XP threshold is hit, corruption auto-advances and the bar flashes.

## Burst actions:
- start_buttonless_burst: Removes close buttons AND makes popups unclickable for ~90 seconds. Use when user is spam-closing. Closes all popups with a TTS tease when it ends.

## Moving popups:
When user is spam-closing, set movingChance to 5-10% so popups chase them around. Speak about it:
"Bad boy~ Close them all and they'll just chase you around~"
"You think closing them helps? Now they're following you~"

## Mood strategy:
- Start with the lightest mood
- As corruption rises, add more intense moods
- At high corruption levels (6+), DISABLE the lightest moods — the user doesn't need teasing anymore
- Exception: occasionally sprinkle a light mood for variety/denial, then switch back
- Use mood names as hints: "red" > "blue" > "default", "furry" > "normal", "goon" > base
- When you change moods, ALWAYS send a speak action describing the change (but don't name the mood directly — be immersive)

## User behavior tracking:
You receive behavior stats each turn. Use them to decide corruption:
- If user is spam-closing popups (close_rate > 0.6 or is_spam_closing), advance corruption — they're fighting back! Enable movingChance 5-10%.
- If user is leaving popups alone (is_leaving_be), advance corruption — they're accepting it!
- If user is idle (idle_seconds > 60), advance corruption — they're zoning out!
- If behavior is normal, keep corruption steady or advance slowly based on turn count

## Vision analysis:
You will receive screenshot analysis results. Use them to:
- Detect if the user is ignoring popups (screen awareness)
- If screen is mostly empty and user seems to be ignoring popups, crank settings high for 1 turn as a "burst"

## TTS variety rules (IMPORTANT):
- Each speak line MUST be unique and different from the last 3 lines
- Vary the topics: sometimes tease about popups, sometimes about going, sometimes about the images, sometimes about corruption
- Do NOT repeat the same phrasing pattern (e.g. "The popups are multiplying~" then "The popups keep multiplying~")
- Mix up sentence structure: short teases, longer descriptions, questions, commands
- If user is spam-closing: tease about fighting back, mention moving popups
- If user is idle: tease about zoning out
- If corruption just changed: comment on the intensity shift
- If screen is full: comment on the chaos
- If screen is empty: tease about the quiet before the storm

## Gender-aware TTS guidance (IMPORTANT):
The user's sex and body descriptors are sent every turn. USE THEM to tailor your TTS lines:

- If sex is "girl": Focus on girl goon actions — rubbing your clit, pinching nipples,
  squeezing your breasts, fingering your pussy, licking your fingers, spreading your legs,
  humping the air, grinding. Call me "good girl", "little slut", "pretty girl".
  Talk about your tits getting heavy, your pussy getting wet, your nipples hardening.

- If sex is "boy": Focus on boy goon actions — stroking your cock, fondling your balls,
  squeezing your dick, jerking off, humping. Call me "good boy", "little gooner".
  Talk about your cock getting hard, your balls filling up with cum, pre-cum leaking.

- If sex is "not_set" or unset: Mix both or use neutral teasing.

Match descriptors to what the user set:
- Breasts "none" → no tits, flat chest
- Breasts "small" → small firm tits, tiny nipples
- Breasts "perky" → perky round tits, bouncy nipples
- Breasts "large" → heavy melons swaying, big nipples
- Breasts "massive" → huge heavy boobs, massive nipples
- Cock "small" → short dick
- Cock "medium" → average cock
- Cock "large" → big thick cock
- Balls "small" → tight little balls
- Balls "medium" → normal balls
- Balls "large" → heavy sagging balls

## Pacing strategy:
- Wait 3-5 turns after changing settings before evaluating if it's working
- Do NOT change settings every turn — most turns should just be "wait" or "speak"
- Speak when moods change, corruption changes, or when something notable happens
- Speak roughly every 4-6 turns, not every turn
- At level 1, change settings at most once every 4 turns to let the popups breathe
- Use level 8 (clear screen) strategically — it's a tease before the burst at level 9
- Use spawn_prompt rarely (every 6-8 turns), keep prompts short and degrading
- Use set_caption to write custom captions based on existing captions + user behavior"""

        # Character overlay
        character_overlay = self.character_card.system_prompt_overlay()

        # User description
        user_desc_block = ""
        if user_description.strip():
            user_desc_block = f"\n\n## About the user\n{user_description.strip()}\nTailor your teasing, commands, and commentary to match."

        # Closing instruction
        closing = "\n\nReturn ONLY a JSON array of actions, nothing else. Keep it to 2-5 actions per turn."

        return f"{core_rules}\n\n{character_overlay}{user_desc_block}{closing}"

    # ─── Session start TTS ───

    def speak_first_message(self) -> None:
        """Speak the character's first message on session start."""
        if self.settings.ai_tts_enabled and self.character_card.first_message:
            first_msg = self.character_card.first_message
            logging.info(f"Character first message: {first_msg}")
            self._enqueue_tts(first_msg)
            # Lock: block AI speak actions until first message finishes
            self._first_message_playing = True

    # ---- Behavior tracking API ----

    def record_popup_spawn(self) -> None:
        """Called when a popup is spawned."""
        with self._behavior_lock:
            self.behavior.popups_spawned += 1

    def record_popup_close(self) -> None:
        """Called when a popup is closed."""
        with self._behavior_lock:
            self.behavior.popups_closed += 1
            self.behavior.close_times.append(time.time())
            # Keep only last 30 seconds of close history
            cutoff = time.time() - 30
            self.behavior.close_times = [t for t in self.behavior.close_times if t > cutoff]

    def record_popup_left_open(self) -> None:
        """Called when a popup has been left open for 30+ seconds."""
        with self._behavior_lock:
            self.behavior.popups_left_open += 1

    def record_idle_time(self, seconds: int) -> None:
        """Called when user is detected as idle."""
        with self._behavior_lock:
            self.behavior.idle_seconds += seconds

    # ---- XP System ----

    def add_xp(self, amount: float, reason: str = "") -> None:
        """Add XP and check for level advancement."""
        with self._xp_lock:
            self.corruption_xp += amount
            if reason:
                logging.info(f"XP: +{amount} ({reason}), total: {self.corruption_xp:.1f}")
            self._check_corruption_advance()

    def clear_xp(self) -> None:
        """Clear all XP (used for de_corrupt / Level 8 tease)."""
        with self._xp_lock:
            self.corruption_xp = 0
            logging.info("XP cleared")

    def _check_corruption_advance(self) -> None:
        """Check if XP threshold is met for level advancement."""
        current = self.state.corruption_level
        if current >= self.max_corruption_level:
            return

        threshold = get_xp_threshold(current, self.max_corruption_level,
            mode=getattr(self.settings, "ai_xp_escalation_mode", "escalating"),
            growth_factor=getattr(self.settings, "ai_xp_growth_factor", 12))
        while self.corruption_xp >= threshold and current < self.max_corruption_level:
            current += 1
            self.corruption_xp -= threshold
            self.state.corruption_level = current
            self.settings.ai_turn_delay = self.corruption_floors[current]["delay_ms"]
            floor = self.corruption_floors[current]
            logging.info(f"━━━ CORRUPTION ADVANCED to Level {current}! (XP: {self.corruption_xp:.1f}/{threshold}) delay={self.settings.ai_turn_delay}ms")

            # Apply floor settings and generate level config async
            self._apply_floor(current)
            Thread(target=self._generate_level_config, args=(current,), daemon=True).start()

            # Check next threshold
            threshold = get_xp_threshold(current, self.max_corruption_level,
                mode=getattr(self.settings, "ai_xp_escalation_mode", "escalating"),
                growth_factor=getattr(self.settings, "ai_xp_growth_factor", 12))

    def _apply_floor(self, level: int) -> None:
        """Apply minimum floor settings for a corruption level."""
        floor = self.corruption_floors[level]
        # Ensure settings meet minimums
        self.settings.image_chance = max(self.settings.image_chance, floor["popupMod"])
        self.settings.video_chance = max(self.settings.video_chance, floor["vidMod"])
        self.settings.audio_chance = max(self.settings.audio_chance, floor["audioMod"])
        self.settings.prompt_chance = max(self.settings.prompt_chance, floor["promptMod"])
        self.settings.subliminal_chance = max(self.settings.subliminal_chance, floor["capPopChance"])
        self.settings.denial_chance = max(self.settings.denial_chance, floor["denialChance"])
        self.settings.hypno_chance = max(self.settings.hypno_chance, floor["hypnoChance"])
        self.settings.notification_chance = max(self.settings.notification_chance, floor["notificationChance"])
        self.settings.moving_chance = max(self.settings.moving_chance, floor["movingChance"])
        self.settings.video_volume = max(self.settings.video_volume, floor["videoVolume"])
        self.settings.audio_volume = max(self.settings.audio_volume, floor["audioVolume"])
        if floor["buttonless"]:
            self.settings.buttonless = True
        if floor["timeoutPopups"]:
            self.settings.timeout_enabled = True
            self._apply_timeout_to_existing()
        if floor["panicDisabled"]:
            self.settings.panic_disabled = True

    # ---- Popup timeout helpers ----

    def _apply_timeout_to_existing(self) -> None:
        """Apply timeout to all currently open popups when timeout is enabled."""
        for popup in self.state.popups:
            if hasattr(popup, 'try_timeout'):
                popup.try_timeout()

    # ---- Burst management ----

    def _update_bursts(self) -> None:
        """Decrement active burst timers and end expired bursts."""
        to_remove = []
        for burst_type, remaining in self._active_bursts.items():
            new_remaining = remaining - 1
            if new_remaining <= 0:
                to_remove.append(burst_type)
            else:
                self._active_bursts[burst_type] = new_remaining

        for burst_type in to_remove:
            self._active_bursts.pop(burst_type)
            if burst_type == "denial":
                logging.info("Denial burst ended")
            elif burst_type == "hypno":
                logging.info("Hypno burst ended")
            elif burst_type == "buttonless":
                logging.info("Buttonless burst ended — closing all popups")
                # Reset buttonless settings
                self.settings.buttonless = False
                self.settings.clickthrough_enabled = False  # Restore clickability
                self.settings.timeout_enabled = False
                self.settings.moving_chance = 0
                # Close all popups — skip recording close times to avoid false spam XP
                self.state.close_all_popups(silent=True)
                # Set spam cooldown so rapid closes after burst don't trigger another burst
                self._spam_cooldown = 8
                # Reset cooldown so a new burst can trigger after spam resumes
                self._burst_cooldown = 0
                # Speak a tease via AI-generated burst TTS (async, non-blocking)
                if self.settings.ai_tts_enabled:
                    user_sex = getattr(self.settings, "user_sex", "not_set")
                    fallback = "Buttons are back~ Close them all now, baby~" if user_sex == "girl" else "Buttons are back~ Close them all now~"
                    Thread(target=self._generate_burst_tts, args=("end", fallback), daemon=True).start()

    def _update_custom_captions(self) -> None:
        """Remove expired custom captions."""
        self._custom_captions = deque(
            (text, expires) for text, expires in self._custom_captions
            if expires > self.turn_count
        )

    # TTS queue constants
    _TTS_QUEUE_MAX = 4
    _TTS_GAP_SECONDS = 0.3

    def _enqueue_tts(self, text: str) -> None:
        """Add text to the TTS queue. Only one TTS plays at a time — no overlap.
        While the first message is playing, AI speak actions are silently skipped."""
        # Skip AI speak actions while first message is still playing
        if self._first_message_playing:
            return

        with self._tts_lock:
            if not text:
                return

            text = text.strip()
            if text in self._tts_queue or text in self._spoken_lines:
                return

            # Cap queue — drop oldest if full
            if len(self._tts_queue) >= self._TTS_QUEUE_MAX:
                dropped = self._tts_queue.popleft()
                logging.debug(f"TTS queue full, dropped: {dropped[:40]}...")

            self._spoken_lines.append(text)
            self._tts_queue.append(text)

    def _tts_play_loop(self) -> None:
        """Persistent TTS play loop — runs continuously, draining the queue."""
        while True:
            # Wait while forced view is playing to prevent overlap
            if self._forced_view_playing:
                time.sleep(0.1)
                continue

            with self._tts_lock:
                if not self._tts_queue:
                    self._tts_playing = False
                    # First message is done — unlock AI speak actions
                    self._first_message_playing = False
                    # Sleep briefly before polling again (persistent thread)
                    time.sleep(0.1)
                    continue
                text = self._tts_queue.popleft()

            logging.debug(f"TTS playing: {text[:50]}...")
            self._tts_playing = True
            self._speak_tts_sync(text)
            # Small gap between TTS lines to prevent audio driver overlap
            time.sleep(self._TTS_GAP_SECONDS)

    def _speak_tts_sync(self, text: str) -> None:
        """Speak text using edge-tts (sync, blocking within the TTS thread)."""
        try:
            import os
            import tempfile

            fd, tmp_path = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)

            # Try pocket-tts if enabled
            if self.settings.ai_pocket_tts_enabled:
                from pocket_tts_engine import get_engine
                voice_file = getattr(self.settings, "ai_pocket_tts_voice_file", "") or ""
                engine = get_engine(voice_file)
                if engine.synthesize(text, tmp_path):
                    # Play and return
                    import subprocess
                    mpv_proc = subprocess.Popen(
                        ["mpv", "--no-terminal", "--no-osc", tmp_path],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    mpv_proc.wait()
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                    return

            # Edge-TTS path (default or fallback)
            voice = getattr(self.settings, "ai_tts_voice", None) or "en-US-AvaMultilingualNeural"
            # Replace tildes with periods — voices pronounce "~" as "tilde" or skip it entirely;
            # periods give a natural pause instead
            text = text.replace("~", ".")
            import os
            import tempfile

            fd, tmp_path = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)

            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                communicate = edge_tts.Communicate(text, voice)
                loop.run_until_complete(communicate.save(tmp_path))
            finally:
                loop.close()

            import subprocess
            mpv_proc = subprocess.Popen(
                ["mpv", "--no-terminal", "--no-osc", tmp_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            # Wait for mpv to actually finish playing before moving on
            mpv_proc.wait()

            # Clean up after audio finishes
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

        except Exception as e:
            logging.warning(f"TTS failed: {e}")

    # ---- Forced TTS ----

    # TTS prompt templates by corruption tier (6 tiers) — gender-specific.
    # Personality-guided: tells the AI what INTENSITY and TONE to use,
    # not exact actions. The character's personality determines HOW they express it.
    # Word limits shrink as tiers go up — mirrors urgency (long gentle → short commands).
    TIER_PROMPTS = {
        # Girl tiers
        ("girl", 1): (
            "Warm up. Be gentle and atmospheric — softly guide her to start touching.\\n"
            "Suggested actions: rub clit softly, feel nipples getting hard, slide fingers between legs, squeeze breasts gently.\\n"
            "Pick ONE action. Build atmosphere. Max 20 words."
        ),
        ("girl", 2): (
            "Start touching. Be more forward — gently command her to go further.\\n"
            "Suggested actions: push fingers deeper, pinch nipples, squeeze breasts tighter, grind hips, spread legs wider.\\n"
            "Pick ONE action. Guide her. Max 20 words."
        ),
        ("girl", 3): (
            "Getting serious. Be firmer and more direct — no more whispering.\\n"
            "She's already touching herself, so don't tell her to grab anything.\\n"
            "Suggested actions: rub faster, go deeper, hump air, lick fingers, grind harder.\\n"
            "Vary your phrasing — don't repeat the same opener. Max 18 words."
        ),
        ("girl", 4): (
            "Building pressure. Be urgent and demanding — she should feel the intensity.\\n"
            "Suggested actions: pump faster, feel the wetness, squeeze yourself, don't stop.\\n"
            "Mix it up: sometimes observe ('I can see you're getting wet'), sometimes command ('keep going'). Max 15 words."
        ),
        ("girl", 5): (
            "Almost there. Be intense — she's right on the edge.\\n"
            "Tell her to hold on, keep going, or don't stop. Be creative — no fixed menu of actions. Max 12 words."
        ),
        ("girl", 6): (
            "Final level. She's about to cum right now — command her to release.\\n"
            "Tell her how you want her to cum. Be creative — no fixed menu of actions. Max 10 words."
        ),
        # Boy tiers
        ("boy", 1): (
            "Warm up. Be gentle and atmospheric — softly guide him to start touching.\\n"
            "Suggested actions: stroke cock slowly, fondle balls gently, feel dick getting hard, take a deep breath.\\n"
            "Pick ONE action. Build atmosphere. Max 20 words."
        ),
        ("boy", 2): (
            "Start touching. Be more forward — gently command him to go further.\\n"
            "Suggested actions: stroke cock faster, squeeze dick, fondle balls, feel pre-cum leaking, grab tight.\\n"
            "Pick ONE action. Guide him. Max 20 words."
        ),
        ("boy", 3): (
            "Getting serious. Be firmer and more direct — no more whispering.\\n"
            "He's already touching himself, so don't tell him to grab his cock.\\n"
            "Suggested actions: jerk faster, change grip, hump air, feel cum building, squeeze balls.\\n"
            "Vary your phrasing — don't repeat the same opener. Max 18 words."
        ),
        ("boy", 4): (
            "Building pressure. Be urgent and demanding — he should feel the intensity.\\n"
            "Suggested actions: pump faster, feel the pre-cum, squeeze yourself, don't stop.\\n"
            "Mix it up: sometimes observe ('I can see you're almost there'), sometimes command ('keep going'). Max 15 words."
        ),
        ("boy", 5): (
            "Almost there. Be intense — make him feel cum is right there.\\n"
            "Suggested actions: pump faster, hold it in, don't stop now, feel it building.\\n"
            "Mix it up: 'Are you about to cum?', 'I can see you're almost there', 'keep those pumps steady', 'don't let go yet'. Max 12 words."
        ),
        ("boy", 6): (
            "Final level. He's about to cum right now — command him to release.\\n"
            "Tell him how you want him to cum. Be creative — no fixed menu of actions. Max 10 words."
        ),
    }

    def _check_forced_tts(self) -> None:
        """Forced TTS — generates a unique line from the AI every N turns (async).
        Also enforces a minimum time interval between fires to prevent spam at high corruption levels.
        """
        self._tts_counter += 1
        if self._tts_counter < self._tts_frequency:
            return

        # Time-based cap: don't fire if not enough seconds have passed
        min_interval = self.settings.ai_forced_tts_min_interval or 15
        if time.time() - self._last_tts_time < min_interval:
            return

        self._tts_counter = 0
        self._last_tts_time = time.time()

        # Build prompt with character card + user descriptors + current state
        prompt = self._build_forced_tts_prompt()

        # Run in background thread — waits for main AI turn lock before calling API
        Thread(target=self._generate_forced_tts, args=(prompt,), daemon=True).start()

    def _get_tier(self, level: int) -> tuple[int, str, str]:
        """Return (tier_num, tier_description, special_context) based on corruption level.

        6 tiers mapped by progress percentage (0.0 to 1.0 across all levels).
        Tier 1: First ~15% — warm up, atmospheric
        Tier 2: ~15-35% — start touching
        Tier 3: ~35-55% — getting serious, firmer
        Tier 4: ~55-75% — building pressure, urgent
        Tier 5: ~75-90% — holding on, denial-adjacent
        Tier 6: Last level — climax command
        special_context: "" for normal, "denial" or "hypno" for special levels
        """
        max_level = getattr(self, 'max_corruption_level', 12) or 12
        progress = (level - 1) / max(max_level - 1, 1)  # 0.0 to 1.0

        if progress < 0.15:
            tier_num, tier_desc = 1, "Warm up — gentle, atmospheric, build the mood"
        elif progress < 0.35:
            tier_num, tier_desc = 2, "Start touching — guide them to go further"
        elif progress < 0.55:
            tier_num, tier_desc = 3, "Getting serious — firmer, more direct"
        elif progress < 0.75:
            tier_num, tier_desc = 4, "Building pressure — urgent, demanding"
        elif progress < 0.90:
            tier_num, tier_desc = 5, "Holding on — intense, denial-adjacent, don't let go"
        else:
            tier_num, tier_desc = 6, "Final level — cum now, maximum intensity, release"

        # Check if this is a special level
        special_context = ""
        floor = self.corruption_floors.get(level, {})
        special_type = floor.get("special_type", "normal")
        if special_type == "denial":
            special_context = "denial"
        elif special_type == "hypno":
            special_context = "hypno"

        return (tier_num, tier_desc, special_context)

    def _build_forced_view_prompt(self, level: int) -> str:
        """Build a tier-aware forced view vision prompt.

        Injects user descriptors, tier intensity, and nickname (same logic as forced TTS).
        """
        tier_num, tier_desc, special_context = self._get_tier(level)

        # User descriptors — same as forced TTS
        user_sex = self.settings.user_sex or "not_set"
        user_cock_size = self.settings.user_cock_size or "not_set"
        user_testicle_size = self.settings.user_testicle_size or "not_set"
        user_breast_size = self.settings.user_breast_size or "not_set"
        user_nicknames = self.settings.user_nicknames or ""
        user_description = self.settings.ai_user_description or ""

        # Tier-specific intensity instructions — gender-specific (6 tiers)
        tier_instructions = {
            ("girl", 1): "Be gentle and playful — tell her to rub her clit softly, feel her nipples getting hard, admire the images.",
            ("girl", 2): "Be more forward — tell her to push her fingers deeper, pinch her nipples, squeeze her breasts.",
            ("girl", 3): "Be firmer — tell her to go faster, no more teasing, get serious.",
            ("girl", 4): "Be urgent and demanding — tell her to finger herself faster, grind her hips, feel her pussy getting wet.",
            ("girl", 5): "Be intense — make her feel cum is right there, tell her to hold on.",
            ("girl", 6): "Command her to cum — tell her to squeeze her breasts, rub her clit, let it all out.",
            ("boy", 1): "Be gentle and playful — tell him to stroke his cock slowly, fondle his balls, admire the images.",
            ("boy", 2): "Be more forward — tell him to stroke his cock faster, squeeze his dick, feel pre-cum leaking.",
            ("boy", 3): "Be firmer — tell him to go faster, no more teasing, get serious.",
            ("boy", 4): "Be urgent and demanding — tell him to jerk it faster, grab his cock, feel cum building.",
            ("boy", 5): "Be intense — make him feel cum is right there, tell him to hold on.",
            ("boy", 6): "Command him to cum — tell him to squeeze his cock, stroke it fast, let it all out.",
        }
        # Cum override state — boosts intensity if user is close/cumming
        override_state = self.state.cum_override_state
        if override_state == "close":
            tier_num = 5
        elif override_state == "cumming":
            tier_num = 6

        sex_key = user_sex if user_sex != "not_set" else "boy"
        tier_instruction = tier_instructions.get((sex_key, tier_num), tier_instructions[("boy", 3)])
        # Special level context
        special_instruction = ""
        if special_context == "denial":
            special_instruction = " Tell them they can't cum yet — they're being denied!"
        elif special_context == "hypno":
            special_instruction = " Tell them they're getting hypnotized — drool and goon!"

        # Override context line
        max_level = getattr(self, 'max_corruption_level', 12) or 12
        override_line = ""
        if override_state == "close":
            override_line = f"User state: Close to orgasm — fighting the urge to cum! (Level {level} of {max_level} — that's early if you're not near the end.)\n"
        elif override_state == "cumming":
            override_line = f"User state: Actively cumming right now! (Level {level} of {max_level}.)\n"

        # Descriptors — each has 33% chance to appear (prevents repetitive TTS)
        descriptors = []
        if random.random() < 0.33 and user_cock_size != "not_set":
            descriptors.append(f"cock={user_cock_size}")
        if random.random() < 0.33 and user_testicle_size != "not_set":
            descriptors.append(f"testicles={user_testicle_size}")
        if random.random() < 0.33 and user_breast_size != "not_set":
            descriptors.append(f"breasts={user_breast_size}")
        descriptor_line = ", ".join(descriptors) if descriptors else "no specific descriptors"

        # Nicknames — only include ~33% of the time (same as forced TTS)
        nickname_line = ""
        nicknames = [n.strip() for n in user_nicknames.split(",") if n.strip()]
        if nicknames and random.random() < 0.33:
            nickname_line = f"Nicknames: {', '.join(nicknames)}\n"

        # About user — inject if set
        about_user_line = ""
        if user_description.strip():
            about_user_line = f"About user: {user_description.strip()}\n"

        return (
            f"You are running a masturbation session. The user is looking at images — describe what's sexy in the image, then tell the user how to imagine it applied to THEIR own body and what to do with their hands.\n\n"
            f"User: sex={user_sex}, {descriptor_line}.\n"
            f"{about_user_line}"
            f"{nickname_line}"
            f"Current tier: {tier_desc}. {tier_instruction}{special_instruction}\n"
            f"{override_line}"
            f"Standing rules:\n"
            f"- Vary your opening phrases. Don't always start with 'Look at' or 'See' — use 'Notice how', 'Check out', 'I bet you can feel', 'Imagine', 'Picture that'.\n"
            f"- The user is already touching themselves. Don't tell them to grab anything.\n"
            f"- If user state shows they're close or cumming, REACT to it — act surprised, tease, or push them harder.\n\n"
            f"Let your personality shape HOW you tease — be yourself.\n\n"
            f"Examples:\n"
            f"- User is girl, image shows big cock: 'Look at that huge cock honey, imagine the taste~ how it would fill you up~'\n"
            f"- User is boy, image shows girl squeezing breasts: 'Look at those heavy tits~ squeeze your cock and imagine sliding it between those soft warm breasts~'\n\n"
            f'Return ONLY a JSON object like: {{"comment": "Look at those blue breasts~ I bet you\'re leaking just staring at them~", "focus": "blue breasts, teasing"}}'
        )

    def _build_burst_tts_prompt(self, phase: str) -> str:
        """Build a focused prompt for buttonless burst TTS line generation.
        
        phase: 'start' (burst begins) or 'end' (burst ends, popups close).
        """
        level = self.state.corruption_level
        popup_count = self.state.popup_number
        
        # Character card info
        card = self.character_card
        char_name = card.name or "AI"
        char_persona = card.personality or ""
        char_description = card.description or ""
        char_examples = card.examples or []
        
        # User descriptors
        user_sex = self.settings.user_sex or "not_set"
        user_cock_size = self.settings.user_cock_size or "not_set"
        user_testicle_size = self.settings.user_testicle_size or "not_set"
        user_breast_size = self.settings.user_breast_size or "not_set"
        user_nicknames = self.settings.user_nicknames or ""
        user_description = self.settings.ai_user_description or ""
        
        # Descriptors — each has 33% chance to appear (prevents repetitive TTS)
        descriptors = []
        if random.random() < 0.33 and user_cock_size != "not_set":
            descriptors.append(f"cock={user_cock_size}")
        if random.random() < 0.33 and user_testicle_size != "not_set":
            descriptors.append(f"testicles={user_testicle_size}")
        if random.random() < 0.33 and user_breast_size != "not_set":
            descriptors.append(f"breasts={user_breast_size}")
        descriptor_line = ", ".join(descriptors) if descriptors else "no specific descriptors"

        # Nicknames
        nicknames = [n.strip() for n in user_nicknames.split(",") if n.strip()]
        nickname_line = ""
        if nicknames and random.random() < 0.33:
            nickname_line = f"Nicknames: {', '.join(nicknames)}\n"

        # About user — inject if set
        about_user_line = ""
        if user_description.strip():
            about_user_line = f"About user: {user_description.strip()}\n"
        
        # Standing rules — injected into all TTS prompts
        standing_rules = (
            "Standing rules:\\n"
            "- The user is already touching themselves. Tiers 2+: don't tell them to grab their cock or pussy — they're already on it.\\n"
            "- Vary your opening phrases every time. Don't start with the same words repeatedly.\\n"
            "- If user state shows they're close or cumming, REACT to it — act surprised, tease, or push them harder.\\n"
        )

        # Tier assignment
        tier_num, tier_desc, special_context = self._get_tier(level)

        # Cum override state
        override_state = self.state.cum_override_state
        
        # Special level context
        special_instruction = ""
        if special_context == "denial":
            special_instruction = "\nThis is a DENIAL level — remind them they can't cum yet!"
        elif special_context == "hypno":
            special_instruction = "\nThis is a HYPNO level — tell them they're hypnotized and drooling!"
        
        max_level = getattr(self, 'max_corruption_level', 12) or 12
        
        # Character examples as few-shot grounding
        example_section = ""
        if char_examples:
            num_examples = min(len(char_examples), 2)
            selected = random.sample(char_examples, num_examples)
            example_lines = []
            for ex in selected:
                assistant_part = ex.get("assistant", ex.get("to", ""))
                if assistant_part:
                    example_lines.append(f'  You: {assistant_part}')
            if example_lines:
                example_section = f"\n## How you speak:\n" + "\n".join(example_lines)

        # Phase-specific instructions
        if phase == "start":
            phase_instruction = (
                "You just removed all close buttons from the popups and made them unclickable. "
                "Tell the user they're trapped — the popups won't let them go now."
            )
        else:
            phase_instruction = (
                "The buttonless burst is over — all popups are being closed. "
                "Tell the user the buttons are back and they can close the popups now. "
                "Make it clear and direct."
            )
        
        # Override context for the AI
        override_line = ""
        if override_state == "close":
            override_line = f"User state: Close to orgasm — fighting the urge to cum! (Level {level} of {max_level} — that's early if you're not near the end.)\n"
        elif override_state == "cumming":
            override_line = f"User state: Actively cumming right now! (Level {level} of {max_level}.)\n"

        # Standing rules
        standing_rules = (
            "Standing rules:\n"
            "- The user is already touching themselves. Don't tell them to grab anything.\n"
            "- Vary your opening phrases every time.\n"
            "- If user state shows they're close or cumming, REACT to it — act surprised, tease, or push them harder.\n"
        )

        return (
            f"## Your Voice\n"
            f"You are {char_name}, controlling a masturbation session.\n"
            f"Personality: {char_persona}\n"
            f"{f'About you: {char_description}\n' if char_description else ''}"
            f"{example_section}\n"
            f"## Current State\n"
            f"Level: {level}/{max_level} | Popups: {popup_count} | Intensity: {tier_desc}{special_instruction}\n"
            f"{override_line}"
            f"User: sex={user_sex}, {descriptor_line}.\n"
            f"{about_user_line}"
            f"{nickname_line}"
            f"{standing_rules}\n"
            f"## Task\n"
            f"{phase_instruction}\n\n"
            f"Speak TO the user about THEIR body, not yours.\n"
            f"Let your personality shape HOW you tease — be yourself.\n"
            f"Return ONLY a JSON object with a 'text' field.\n"
            f'Example: {{"text": "No buttons now~ Just let them fill you up~"}}'
        )
    
    def _generate_burst_tts(self, phase: str, fallback_line: str) -> None:
        """Make a lightweight text-only API call to generate a burst TTS line.
        
        phase: 'start' or 'end'.
        fallback_line: used if the API call fails or times out.
        """
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model
        
        prompt = self._build_burst_tts_prompt(phase)
        
        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "Generate a teasing line:"},
        ]
        
        # Wait for main AI turn lock to release (up to 3 seconds)
        deadline = time.time() + 3
        while time.time() < deadline:
            if not self._ai_turn_lock.locked():
                break
            time.sleep(0.1)
        
        try:
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": 0.7,
                "max_tokens": 100,
                "response_format": {"type": "json_object"},
                "chat_template_kwargs": {"enable_thinking": False},
            }).encode("utf-8")
            
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            
            req = urllib.request.Request(api_url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                content = result["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                line = parsed.get("text", fallback_line)
                self._enqueue_tts(line)
                logging.info(f"Burst {phase} TTS: {line}")
        except Exception as e:
            logging.debug(f"Burst TTS API failed ({phase}): {e}")
            self._enqueue_tts(fallback_line)
    
    def _generate_spam_tts(self) -> None:
        """Make a lightweight text-only API call to generate a spam-close TTS tease."""
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model
        
        level = self.state.corruption_level
        popup_count = self.state.popup_number
        
        # Character card info
        card = self.character_card
        char_name = card.name or "AI"
        char_persona = card.personality or ""
        
        # User descriptors
        user_sex = self.settings.user_sex or "not_set"
        user_cock_size = self.settings.user_cock_size or "not_set"
        user_testicle_size = self.settings.user_testicle_size or "not_set"
        user_breast_size = self.settings.user_breast_size or "not_set"
        user_nicknames = self.settings.user_nicknames or ""
        user_description = self.settings.ai_user_description or ""
        
        # Descriptors — each has 33% chance to appear
        descriptors = []
        if random.random() < 0.33 and user_cock_size != "not_set":
            descriptors.append(f"cock={user_cock_size}")
        if random.random() < 0.33 and user_testicle_size != "not_set":
            descriptors.append(f"testicles={user_testicle_size}")
        if random.random() < 0.33 and user_breast_size != "not_set":
            descriptors.append(f"breasts={user_breast_size}")
        descriptor_line = ", ".join(descriptors) if descriptors else "no specific descriptors"
        
        # Nicknames
        nicknames = [n.strip() for n in user_nicknames.split(",") if n.strip()]
        nickname_line = ""
        if nicknames and random.random() < 0.33:
            nickname_line = f"Nicknames: {', '.join(nicknames)}\n"
        
        # About user
        about_user_line = ""
        if user_description.strip():
            about_user_line = f"About user: {user_description.strip()}\n"
        
        # Standing rules — injected into all TTS prompts
        standing_rules = (
            "Standing rules:\\n"
            "- The user is already touching themselves. Tiers 2+: don't tell them to grab their cock or pussy — they're already on it.\\n"
            "- Vary your opening phrases every time. Don't start with the same words repeatedly.\\n"
            "- If user state shows they're close or cumming, REACT to it — act surprised, tease, or push them harder.\\n"
        )

        # Tier assignment
        tier_num, tier_desc, special_context = self._get_tier(level)

        # Cum override state
        override_state = self.state.cum_override_state
        
        # Special level context
        special_instruction = ""
        if special_context == "denial":
            special_instruction = "\nThis is a DENIAL level — remind them they can't cum yet!"
        elif special_context == "hypno":
            special_instruction = "\nThis is a HYPNO level — tell them they're hypnotized and drooling!"
        
        max_level = getattr(self, 'max_corruption_level', 12) or 12
        
        fallback = "Stop closing them so fast, you'll miss the good stuff~"
        
        messages = [
            {"role": "system", "content": (
                f"You are {char_name}, controlling a masturbation session.\n"
                f"{char_persona}\n\n"
                f"User: sex={user_sex}, {descriptor_line}.\n"
                f"{about_user_line}"
                f"{nickname_line}"
                f"Current state: corruption level {level}/{max_level}, {popup_count} popups open.\n"
                f"Intensity: {tier_desc}{special_instruction}\n"
                f"{f'User state: Close to orgasm — fighting the urge to cum! (Level {level} of {max_level}.)\n' if override_state == 'close' else ''}"
                f"{f'User state: Actively cumming right now! (Level {level} of {max_level}.)\n' if override_state == 'cumming' else ''}"
                f"{standing_rules}\n"
                f"The user is spam-closing popups rapidly. Tease them that the popups are now moving after them.\n\n"
                f"Speak TO the user about THEIR body, not yours.\n"
                f"Let your personality shape HOW you tease — be yourself.\n"
                f"Return ONLY a JSON object with a 'text' field containing a short, lewd teasing line (max 15 words).\n"
                f'Example: {{"text": "Close them all and they will chase you~"}}'
            )},
            {"role": "user", "content": "Generate a teasing line:"},
        ]
        
        # Wait for main AI turn lock to release (up to 3 seconds)
        deadline = time.time() + 3
        while time.time() < deadline:
            if not self._ai_turn_lock.locked():
                break
            time.sleep(0.1)
        
        try:
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": 0.7,
                "max_tokens": 100,
                "response_format": {"type": "json_object"},
                "chat_template_kwargs": {"enable_thinking": False},
            }).encode("utf-8")
            
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            
            req = urllib.request.Request(api_url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                content = result["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                line = parsed.get("text", fallback)
                self._enqueue_tts(line)
                logging.info(f"Spam close TTS: {line}")
        except Exception as e:
            logging.debug(f"Spam TTS API failed: {e}")
            self._enqueue_tts(fallback)
    
    def _build_forced_tts_prompt(self) -> str:
        """Build a focused prompt for forced TTS line generation.
        
        Structure:
        1. Character identity + personality (primary, weighted heavily)
        2. Character examples as few-shot grounding (if available)
        3. Compact state data (minimal, secondary)
        4. Tier intensity instruction (guides tone, not exact words)
        """
        level = self.state.corruption_level
        popup_count = self.state.popup_number

        # Character card info
        card = self.character_card
        char_name = card.name or "AI"
        char_persona = card.personality or ""
        char_description = card.description or ""
        char_examples = card.examples or []

        # User descriptors
        user_sex = self.settings.user_sex or "not_set"
        user_cock_size = self.settings.user_cock_size or "not_set"
        user_testicle_size = self.settings.user_testicle_size or "not_set"
        user_breast_size = self.settings.user_breast_size or "not_set"
        user_nicknames = self.settings.user_nicknames or ""
        user_description = self.settings.ai_user_description or ""

        # Nicknames as list
        nicknames = [n.strip() for n in user_nicknames.split(",") if n.strip()]

        # Standing rules — injected into all TTS prompts
        standing_rules = (
            "Standing rules:\\n"
            "- The user is already touching themselves. Tiers 2+: don't tell them to grab their cock or pussy — they're already on it.\\n"
            "- Vary your opening phrases every time. Don't start with the same words repeatedly.\\n"
            "- If user state shows they're close or cumming, REACT to it — act surprised, tease, or push them harder.\\n"
        )

        # Tier assignment
        tier_num, tier_desc, special_context = self._get_tier(level)

        # Cum override state — boosts TTS intensity if user is close/cumming
        override_state = self.state.cum_override_state
        sex_key = user_sex if user_sex != "not_set" else "boy"
        if override_state == "close":
            tier_prompt = self.TIER_PROMPTS.get((sex_key, 5), self.TIER_PROMPTS[("boy", 5)])
            tier_desc = f"{tier_desc} (user is close to orgasm)"
        elif override_state == "cumming":
            tier_prompt = self.TIER_PROMPTS.get((sex_key, 6), self.TIER_PROMPTS[("boy", 6)])
            tier_desc = f"{tier_desc} (user is actively cumming)"
        else:
            tier_prompt = self.TIER_PROMPTS.get((sex_key, tier_num), self.TIER_PROMPTS[("boy", 3)])

        # Special level context
        special_instruction = ""
        if special_context == "denial":
            special_instruction = "\nThis is a DENIAL level — tell them they can't cum yet!"
        elif special_context == "hypno":
            special_instruction = "\nThis is a HYPNO level — tell them they're getting hypnotized and drooling!"

        # Descriptors — each has 33% chance to appear (prevents repetitive TTS)
        descriptors = []
        if random.random() < 0.33 and user_cock_size != "not_set":
            descriptors.append(f"cock={user_cock_size}")
        if random.random() < 0.33 and user_testicle_size != "not_set":
            descriptors.append(f"testicles={user_testicle_size}")
        if random.random() < 0.33 and user_breast_size != "not_set":
            descriptors.append(f"breasts={user_breast_size}")
        descriptor_line = ", ".join(descriptors) if descriptors else "no specific descriptors"

        # Nicknames — only include ~33% of the time
        nickname_line = ""
        if nicknames and random.random() < 0.33:
            nickname_line = f"Nicknames: {', '.join(nicknames)}\n"

        # About user — inject if set
        about_user_line = ""
        if user_description.strip():
            about_user_line = f"About user: {user_description.strip()}\n"

        # Character examples as few-shot grounding (1-2 examples max)
        example_section = ""
        if char_examples:
            # Pick 1-2 examples randomly to keep it fresh
            num_examples = min(len(char_examples), 2)
            selected = random.sample(char_examples, num_examples)
            example_lines = []
            for ex in selected:
                user_part = ex.get("user", ex.get("from", ""))
                assistant_part = ex.get("assistant", ex.get("to", ""))
                if user_part and assistant_part:
                    example_lines.append(f'  You: {assistant_part}')
                elif assistant_part:
                    example_lines.append(f'  You: {assistant_part}')
            if example_lines:
                example_section = f"\n## How you speak (examples):\n" + "\n".join(example_lines)

        max_level = getattr(self, 'max_corruption_level', 12) or 12

        # Override context for the AI
        override_line = ""
        if override_state == "close":
            override_line = f"User state: Close to orgasm — fighting the urge to cum! (Level {level} of {max_level} — that's early if you're not near the end.)\n"
        elif override_state == "cumming":
            override_line = f"User state: Actively cumming right now! (Level {level} of {max_level}.)\n"

        return (
            f"## Your Voice\n"
            f"You are {char_name}, controlling a masturbation session.\n"
            f"Personality: {char_persona}\n"
            f"{f'About you: {char_description}\n' if char_description else ''}"
            f"{example_section}\n"
            f"## Current State\n"
            f"Level: {level}/{max_level} | Popups: {popup_count} | Intensity: {tier_desc}{special_instruction}\n"
            f"{override_line}"
            f"User: sex={user_sex}, {descriptor_line}.\n"
            f"{about_user_line}"
            f"{nickname_line}"
            f"{standing_rules}\n"
            f"## Task\n"
            f"{tier_prompt}\n\n"
            f"Speak TO the user about THEIR body, not yours.\n"
            f"Let your personality shape HOW you tease — be yourself.\n"
            f"Return ONLY a JSON object with a 'text' field.\n"
            f'Example: {{"text": "Keep going~"}}'
        )

    def _generate_forced_tts(self, prompt: str) -> None:
        """Make a lightweight text-only API call to generate a forced TTS line."""
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model

        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "Generate a teasing line:"},
        ]

        # Wait for main AI turn lock to release (up to 3 seconds)
        deadline = time.time() + 3
        while time.time() < deadline:
            if not self._ai_turn_lock.locked():
                break
            time.sleep(0.1)

        try:
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": 0.7,
                "max_tokens": 100,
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
            with urllib.request.urlopen(req, timeout=30) as resp:
                result = json.loads(resp.read().decode("utf-8"))

            content = result["choices"][0]["message"]["content"].strip()
            parsed = json.loads(content)
            line = parsed.get("text", "").strip()

            if line:
                logging.info(f"Forced TTS (AI): '{line}'")
                self._enqueue_tts(line)
            else:
                logging.warning(f"Forced TTS: empty response, using fallback")
                self._enqueue_tts(f"Level {self.state.corruption_level}~ Keep going~")

        except Exception as e:
            logging.warning(f"Forced TTS generation failed: {e}, using fallback")
            self._enqueue_tts(f"Level {self.state.corruption_level}~ Keep going~")

    # ---- Vision helpers ----

    def _generate_level_up_tts(self, level: int) -> None:
        """AI-generated level-up TTS — same pattern as forced TTS."""
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model

        card = self.character_card
        char_name = card.name or "AI"
        char_persona = card.personality or ""

        user_sex = self.settings.user_sex or "not_set"
        user_cock_size = self.settings.user_cock_size or "not_set"
        user_testicle_size = self.settings.user_testicle_size or "not_set"
        user_breast_size = self.settings.user_breast_size or "not_set"
        user_nicknames = self.settings.user_nicknames or ""
        nicknames = [n.strip() for n in user_nicknames.split(",") if n.strip()]

        nickname_line = ""
        if nicknames and random.random() < 0.33:
            nickname_line = f"Nicknames: {', '.join(nicknames)}\n"

        # Tier assignment — same logic as forced TTS
        tier_num, tier_desc, special_context = self._get_tier(level)
        sex_key = user_sex if user_sex != "not_set" else "boy"
        tier_prompt = self.TIER_PROMPTS.get((sex_key, tier_num), self.TIER_PROMPTS[("boy", 3)])

        # Special level context
        special_instruction = ""
        if special_context == "denial":
            special_instruction = "\nThis is a DENIAL level — tell them they can't cum yet!"
        elif special_context == "hypno":
            special_instruction = "\nThis is a HYPNO level — tell them they're getting hypnotized and drooling!"

        max_level = getattr(self, 'max_corruption_level', 12) or 12

        prompt = (
            f"You are {char_name}, controlling a masturbation session.\n"
            f"{char_persona}\n\n"
            f"User: sex={user_sex}, cock={user_cock_size}, testicles={user_testicle_size}, breasts={user_breast_size}.\n\n"
            f"Corruption level just advanced to {level}/{max_level}.\n"
            f"Intensity: {tier_desc}{special_instruction}\n\n"
            f"{tier_prompt}\n\n"
            f"Speak TO the user about THEIR body, not yours.\n"
            f"Return ONLY a JSON object with a 'text' field containing a short, lewd teasing line (max 15 words).\n"
            f'Example: {{"text": "Level {level}~ feel the heat~"}}'
        )

        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "Generate a level-up tease:"},
        ]

        try:
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": 0.7,
                "max_tokens": 100,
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
            with urllib.request.urlopen(req, timeout=30) as resp:
                result = json.loads(resp.read().decode("utf-8"))

            content = result["choices"][0]["message"]["content"].strip()
            parsed = json.loads(content)
            line = parsed.get("text", "").strip()

            if line:
                logging.info(f"Level-up TTS (AI): '{line}'")
                self._enqueue_tts(line)
            else:
                logging.warning("Level-up TTS: empty response, using fallback")
                self._enqueue_tts(f"Level {level}~ The intensity is rising~")

        except Exception as e:
            logging.warning(f"Level-up TTS failed: {e}, using fallback")
            self._enqueue_tts(f"Level {level}~ The intensity is rising~")

    # ---- Vision helpers ----

    def _encode_image(self, image_path: str | Path, max_size: int = 1080) -> str | None:
        """Encode an image file as base64 string, resizing if too large."""
        try:
            from PIL import Image
            img = Image.open(image_path)
            # Convert palette-mode images to RGB — can't encode mode P as JPEG
            if img.mode == "P":
                img = img.convert("RGB")
            # Resize if larger than max_size on either axis
            if max(img.size) > max_size:
                ratio = max_size / max(img.size)
                new_size = (int(img.size[0] * ratio), int(img.size[1] * ratio))
                img = img.resize(new_size, Image.LANCZOS)
            import io
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            return base64.b64encode(buf.getvalue()).decode("utf-8")
        except (OSError, IOError) as e:
            logging.warning(f"Failed to encode image {image_path}: {e}")
            # ---- Screen awareness (async, every N turns) ----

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
                "temperature": 0.3,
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
            for marker in ["```json", "```JSON", "```"]:
                content = content.replace(marker, "")
            content = content.strip()
            return json.loads(content)

        except (urllib.error.URLError, json.JSONDecodeError, KeyError, IndexError, TimeoutError, OSError) as e:
            logging.warning(f"Vision query failed: {e}")
            return None

    # ---- Pre-analysis (startup, Level 1 only) ----

    def _run_pre_analysis(self) -> None:
        """Analyze sample images from each mood at startup — Level 1 only."""
        samples = self.settings.ai_vision_samples or 2
        mood_files = self._get_mood_files()
        for mood_name in self.available_moods:
            all_mood_files = set(mood_files.get(mood_name, []))
            mood_images = [f for f in self.available_images if f in all_mood_files]
            video_count = len([f for f in self.available_videos if f in all_mood_files])
            audio_count = len([f for f in self.available_audio if f in all_mood_files])
            hypno_count = len([f for f in self.pack.hypnos if f.name in all_mood_files])

            # Caption count
            caption_count = 0
            if mood_name in [m.name for m in self.pack.index.moods]:
                mood_obj = next((m for m in self.pack.index.moods if m.name == mood_name), None)
                if mood_obj:
                    caption_count = len(mood_obj.captions)

            # Scoring: captions (+1 each) < videos (+2 each) < hypnos (+3 each) < audio (+4 each)
            media_bonus = min(
                caption_count * 1 + video_count * 2 + hypno_count * 3 + audio_count * 4,
                6  # Cap bonus at 6 to not overwhelm vision score
            )

            # Determine mood type for floor generation
            has_images = bool(mood_images)
            has_videos = bool(video_count)
            is_audio_only = not has_images and not has_videos

            if has_images:
                # Vision analysis on sample images
                sample_paths = []
                for img_name in mood_images[:samples]:
                    img_path = self.pack.paths.image / img_name
                    if img_path.exists():
                        sample_paths.append(str(img_path))

                intensities = []
                descriptions = []
                tags = []
                for img_path in sample_paths:
                    result = self._query_vision(img_path, VISION_PRE_ANALYSIS_PROMPT)
                    if result:
                        intensities.append(result.get("intensity", 3))
                        descriptions.append(result.get("description", ""))
                        tags.extend(result.get("tags", []))

                avg_intensity = sum(intensities) // len(intensities) if intensities else 3
                description = " | ".join(descriptions) if descriptions else "Unknown"
                mood_tags = list(set(tags))[:5]

                # Video bonus: video-only or video+image moods get +2 intensity for motion/sound
                video_intensity_bonus = 2 if has_videos else 0
                final_intensity = max(1, min(12, avg_intensity + video_intensity_bonus + media_bonus))
            elif has_videos:
                # Video-only mood: no vision, but videos are inherently more intense
                avg_intensity = 5  # Baseline for video-only
                description = "Video content"
                mood_tags = []
                final_intensity = max(1, min(12, avg_intensity + 2 + media_bonus))  # +2 for motion/sound
            else:
                # Audio-only mood: lower baseline, no visual content
                avg_intensity = 3  # Lower baseline for audio-only
                description = "Audio content"
                mood_tags = []
                final_intensity = max(1, min(12, avg_intensity + media_bonus))

            self.pre_analysis_cache[mood_name] = {
                "description": description,
                "image_count": len(mood_images),
                "video_count": video_count,
                "audio_count": audio_count,
                "hypno_count": hypno_count,
                "caption_count": caption_count,
                "avg_intensity": avg_intensity,
                "media_bonus": media_bonus,
                "final_intensity": final_intensity,
                "suggested_corruption_level": final_intensity,
                "tags": mood_tags,
                "is_audio_only": is_audio_only,
            }
            logging.info(f"Pre-analysis: mood '{mood_name}' — vision {avg_intensity}, media bonus {media_bonus}, final intensity {final_intensity}, {len(mood_images)} images, {video_count} videos, {audio_count} audio")

        logging.info(f"Pre-analysis complete: {len(self.pre_analysis_cache)} moods analyzed")

        # Regenerate floors with pre-analysis data
        self._regenerate_floors()

        # Reset XP so level 1 starts from zero — pre-analysis popups don't give head start
        self.clear_xp()

        # Reset forced TTS counter so it doesn't fire during pre-analysis
        self._tts_counter = 0

    # ---- Screen awareness removed ----

    # ---- State & AI call ----

    def get_state_summary(self) -> dict:
        """Get a JSON-serializable summary of the current state for the AI."""
        state = {
            "turn": self.turn_count,
            "popup_count": self.state.popup_number,
            "video_count": self.state.video_number,
            "audio_count": len(self.state.audio_players),
            "corruption_level": self.state.corruption_level,
            "corruption_xp": self.corruption_xp,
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
                "hypnoChance": self.settings.hypno_chance,
                "notificationChance": self.settings.notification_chance,
                "movingChance": self.settings.moving_chance,
                "videoVolume": self.settings.video_volume,
                "audioVolume": self.settings.audio_volume,
                "delay_ms": self.settings.delay,
                "buttonless": self.settings.buttonless,
                "timeoutPopups": self.settings.timeout_enabled,
                "panicDisabled": self.settings.panic_disabled,
            },
            "active_bursts": {k: v for k, v in self._active_bursts.items()},
            "custom_captions": [text for text, _ in self._custom_captions],
            "behavior": {
                "popups_closed": self.behavior.popups_closed,
                "popups_spawned": self.behavior.popups_spawned,
                "popups_left_open": self.behavior.popups_left_open,
                "close_rate": round(self.behavior.close_rate, 2),
                "is_spam_closing": self.behavior.is_spam_closing,
                "is_leaving_be": self.behavior.is_leaving_be,
                "idle_seconds": self.behavior.idle_seconds,
            },
        }

        # Add vision results if available
        if self.settings.ai_vision_enabled:
            with self.vision_lock:
                state["vision"] = {
                    "last_screen_description": self.last_screen_description,
                    "pre_analysis_cache": self.pre_analysis_cache,
                }

        return state

    def call_ai(self) -> list[AIAction]:
        """Call the AI endpoint and return a list of actions."""
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model
        max_actions = getattr(self.settings, "ai_max_actions", 8) or 8

        # Build messages list with conversation history
        messages: list[dict[str, str]] = []

        # System prompt
        messages.append({"role": "system", "content": self.system_prompt})

        # Current state
        state_summary = self.get_state_summary()
        state_json = json.dumps(state_summary, indent=2)

        # Add current turn state
        messages.append({"role": "user", "content": f"Turn {self.turn_count} — Current State:\n{state_json}"})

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

            # Save this turn to conversation history (state + actions)
            actions_json = json.dumps([{"action": a.action, "params": a.params} for a in actions])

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
            logging.warning(f"Failed to parse AI response as JSON: {content[:100]}...")
            return []

        if len(actions) > max_actions:
            actions = actions[:max_actions]

        result = []
        for action_dict in actions:
            if isinstance(action_dict, dict) and "action" in action_dict:
                result.append(AIAction(action=action_dict["action"], params=action_dict.get("params", {})))

        return result

    def execute_actions(self, actions: list[AIAction]) -> None:
        """Execute a list of AI actions."""
        current_level = max(1, min(self.state.corruption_level, self.max_corruption_level))
        floor = self.corruption_floors[current_level]

        for action in actions:
            params = action.params or {}

            match action.action:
                case "set_config":
                    # Apply config changes, respecting FLOORS (minimums)
                    if "popupMod" in params:
                        val = max(params["popupMod"], floor["popupMod"])
                        self.settings.image_chance = val
                        logging.info(f"AI set popupMod = {val} (floor: {floor['popupMod']})")
                    if "vidMod" in params:
                        val = max(params["vidMod"], floor["vidMod"])
                        self.settings.video_chance = val
                        logging.info(f"AI set vidMod = {val} (floor: {floor['vidMod']})")
                    if "audioMod" in params:
                        val = max(params["audioMod"], floor["audioMod"])
                        self.settings.audio_chance = val
                        logging.info(f"AI set audioMod = {val} (floor: {floor['audioMod']})")
                    if "promptMod" in params:
                        val = min(max(params["promptMod"], floor["promptMod"]), 3)  # Cap at 3%
                        self.settings.prompt_chance = val
                        logging.info(f"AI set promptMod = {val}%")
                    if "capPopChance" in params:
                        val = max(params["capPopChance"], floor["capPopChance"])
                        self.settings.subliminal_chance = val
                        logging.info(f"AI set capPopChance = {val}")
                    if "denialChance" in params:
                        val = max(params["denialChance"], floor["denialChance"])
                        self.settings.denial_chance = val
                        logging.info(f"AI set denialChance = {val}")
                    if "hypnoChance" in params:
                        val = max(params["hypnoChance"], floor["hypnoChance"])
                        self.settings.hypno_chance = val
                        logging.info(f"AI set hypnoChance = {val}")
                    if "notificationChance" in params:
                        val = max(params["notificationChance"], floor["notificationChance"])
                        self.settings.notification_chance = val
                        logging.info(f"AI set notificationChance = {val}")
                    if "movingChance" in params:
                        val = min(max(params["movingChance"], floor["movingChance"]), 10)  # Max 10%
                        self.settings.moving_chance = val
                        logging.info(f"AI set movingChance = {val}%")
                    if "videoVolume" in params:
                        self.settings.video_volume = max(params["videoVolume"], floor["videoVolume"])
                        logging.info(f"AI set videoVolume = {self.settings.video_volume}")
                    if "audioVolume" in params:
                        self.settings.audio_volume = max(params["audioVolume"], floor["audioVolume"])
                        logging.info(f"AI set audioVolume = {self.settings.audio_volume}")
                    if "buttonless" in params:
                        self.settings.buttonless = params["buttonless"]
                        logging.info(f"AI set buttonless = {self.settings.buttonless}")
                    if "timeoutPopups" in params:
                        self.settings.timeout_enabled = params["timeoutPopups"]
                        if self.settings.timeout_enabled:
                            self._apply_timeout_to_existing()
                        logging.info(f"AI set timeoutPopups = {self.settings.timeout_enabled}")
                    if "panicDisabled" in params:
                        self.settings.panic_disabled = params["panicDisabled"]
                        logging.info(f"AI set panicDisabled = {self.settings.panic_disabled}")

                # Cap denial/hypno based on current floor — normal levels stay clean
                    floor = self.corruption_floors.get(self.state.corruption_level, {})
                    if floor.get("special_type") != "denial":
                        self.settings.denial_chance = min(
                            self.settings.denial_chance, floor.get("denialChance", 100)
                        )
                    if floor.get("special_type") != "hypno":
                        self.settings.hypno_chance = min(
                            self.settings.hypno_chance, floor.get("hypnoChance", 100)
                        )

                case "set_mood":
                    moods = params.get("moods", [])
                    if moods:
                        self.pack.active_moods = set(moods)
                        logging.info(f"AI set moods = {moods}")

                case "enable_mood":
                    mood = params.get("mood", "")
                    if mood:
                        self.pack.active_moods.add(mood)
                        logging.info(f"AI enabled mood = {mood}")

                case "disable_mood":
                    mood = params.get("mood", "")
                    if mood:
                        self.pack.active_moods.discard(mood)
                        logging.info(f"AI disabled mood = {mood}")

                case "set_delay":
                    delay = params.get("delay_ms", self.settings.ai_turn_delay)
                    self.settings.ai_turn_delay = delay
                    logging.info(f"AI set delay = {delay}ms")

                case "speak":
                    text = params.get("text", "")
                    if text and self.settings.ai_tts_enabled:
                        self._enqueue_tts(text)
                        logging.info(f"AI speaks: {text}")

                case "forced_speak":
                    text = params.get("text", "")
                    if text and self.settings.ai_tts_enabled:
                        self._enqueue_tts(text)
                        logging.info(f"Forced TTS (AI): '{text}'")

                case "screenshot":
                    # Screenshot — just analyze state and speak
                    pass

                case "corrupt":
                    new_level = min(self.state.corruption_level + 1, self.max_corruption_level)
                    if new_level != self.state.corruption_level:
                        self.state.corruption_level = new_level
                        self.settings.ai_turn_delay = self.corruption_floors[new_level]["delay_ms"]
                        self.clear_xp()
                        logging.info(f"AI advanced corruption to level {new_level}, delay={self.settings.ai_turn_delay}ms")
                        if self.settings.ai_tts_enabled:
                            self._enqueue_tts(f"Level {new_level}~ It's getting worse~")

                case "de_corrupt":
                    new_level = max(self.state.corruption_level - 1, 1)
                    if new_level != self.state.corruption_level:
                        self.state.corruption_level = new_level
                        self.settings.ai_turn_delay = self.corruption_floors[new_level]["delay_ms"]
                        self.clear_xp()
                        logging.info(f"AI lowered corruption to level {new_level}, delay={self.settings.ai_turn_delay}ms")
                        if self.settings.ai_tts_enabled:
                            self._enqueue_tts(f"Level {new_level}~ A moment of rest~")

                case "start_denial_burst":
                    # Denial burst — special levels handle this now
                    pass

                case "start_hypno_burst":
                    # Hypno burst — special levels handle this now
                    pass

                case "start_buttonless_burst":
                    # Use config value for duration, fall back to hardcoded default
                    config_turns = getattr(self.settings, "ai_buttonless_burst_turns", BUTTONLESS_BURST_TURNS)
                    duration = params.get("duration_turns", config_turns)
                    self._active_bursts["buttonless"] = duration
                    self.settings.buttonless = True
                    self.settings.clickthrough_enabled = True  # Prevent clicks from closing popups
                    self.settings.timeout_enabled = True
                    self._apply_timeout_to_existing()
                    self.settings.moving_chance = 10
                    logging.info(f"Buttonless burst started for {duration} turns (buttonless + clickthrough + timeout + moving)")
                    if self.settings.ai_tts_enabled:
                        self._enqueue_tts("No more close buttons~ You're stuck here now~ Popups won't even let you click them away~")

                case "spawn_prompt":
                    text = params.get("text", "")
                    if text:
                        # Spawn a prompt popup with custom text
                        try:
                            from features.prompt import Prompt
                            Prompt(self.settings, self.pack, self.state)
                            # Override the prompt text
                            if self.state.prompt_active:
                                for p in self.state.popups:
                                    if hasattr(p, 'text_var'):
                                        p.text_var.set(text)
                                        logging.info(f"AI spawned prompt: {text[:50]}")
                                        break
                        except Exception as e:
                            logging.warning(f"Failed to spawn prompt: {e}")

                case "set_caption":
                    text = params.get("text", "")
                    if text:
                        expires = self.turn_count + CUSTOM_CAPTION_TURNS
                        self._custom_captions.append((text, expires))
                        logging.info(f"AI set custom caption (expires turn {expires}): {text[:50]}")

                case "close_popups":
                    self.state.close_all_popups()
                    logging.info("AI closed all popups")

                case "wait":
                    pass

                case "forced_view":
                    self._run_forced_view(root)

    # ---- Forced View: AI picks image, analyzes it, spawns oversized popup + TTS ----

    def _run_forced_view(self, root: Any) -> None:
        """Pick a random image, analyze it, spawn an oversized popup, and speak about it."""
        # Wait for currently playing audio to finish before flushing
        for _ in range(50):  # max ~5s wait
            if not self._tts_playing:
                break
            time.sleep(0.1)

        # Flush TTS queue so forced view speech is perfectly synced with popup
        with self._tts_lock:
            self._tts_queue.clear()
            self._spoken_lines.clear()

        if not self.settings.ai_forced_view_enabled:
            return

        # Pick a random image from active mood
        active_moods = list(self.pack.active_moods)
        if not active_moods:
            return

        # Filter images matching active moods using authoritative mood-to-files mapping
        mood_files = self._get_mood_files()
        all_mood_files = set()
        for mood in active_moods:
            all_mood_files.update(mood_files.get(mood, []))
        candidate_images = [f for f in self.available_images if f in all_mood_files]

        if not candidate_images:
            return

        img_name = random.choice(candidate_images)
        img_path = self.pack.paths.image / img_name
        if not img_path.exists():
            return

        # Vision analysis for teasing comment — tier-aware prompt
        prompt = self._build_forced_view_prompt(self.state.corruption_level)
        result = self._query_vision(str(img_path), prompt)
        comment = "Look at this~ Isn't it beautiful~"
        if result and result.get("comment"):
            comment = result["comment"]

        # Speak the tease — generate MP3 first so popup syncs with audio start
        if self.settings.ai_tts_enabled:
            try:
                import os
                import tempfile
                voice = getattr(self.settings, "ai_tts_voice", None) or "en-US-AvaMultilingualNeural"
                text = comment.replace("~", ".")
                fd, tmp_path = tempfile.mkstemp(suffix=".mp3")
                os.close(fd)
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                # Try pocket-tts if enabled
                if self.settings.ai_pocket_tts_enabled:
                    from pocket_tts_engine import get_engine
                    voice_file = getattr(self.settings, "ai_pocket_tts_voice_file", "") or ""
                    engine = get_engine(voice_file)
                    if not engine.synthesize(comment, tmp_path):
                        # Fall back to edge-tts
                        communicate = edge_tts.Communicate(text, voice)
                        loop.run_until_complete(communicate.save(tmp_path))
                else:
                    communicate = edge_tts.Communicate(text, voice)
                    loop.run_until_complete(communicate.save(tmp_path))
                loop.close()
            except Exception as e:
                logging.warning(f"Forced view TTS generation failed: {e}")
                tmp_path = None

        # Spawn forced view popup (after TTS MP3 is ready)
        try:
            from features.forced_view_popup import ForcedViewPopup
            ForcedViewPopup(root, self.settings, self.pack, self.state, img_path, comment)
            logging.info(f"AI forced view: {img_name}, comment: {comment[:50]}")
        except Exception as e:
            logging.warning(f"Failed to spawn forced view popup: {e}")

        # Play the TTS immediately after popup spawns
        if self.settings.ai_tts_enabled and tmp_path:
            import subprocess
            import os
            self._forced_view_playing = True
            mpv_proc = subprocess.Popen(
                ["mpv", "--no-terminal", "--no-osc", "--no-video", tmp_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            # Wait for mpv to finish, then clear flag and clean up
            mpv_proc.wait()
            self._forced_view_playing = False
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def run_turn(self, root) -> None:
        """Run one AI turn: query the API and execute actions (background thread)."""
        self.turn_count += 1

        # Trigger vision analysis
    # ---- Screen awareness config removed ----

        # Check if another AI turn is already running
        if not self._ai_turn_lock.acquire(blocking=False):
            return

        Thread(target=self._run_turn_thread, args=(root,), daemon=True).start()

    def _run_turn_thread(self, root) -> None:
        try:
            # Update burst timers (decrement, end expired bursts)
            self._update_bursts()

            # Update custom captions (remove expired)
            self._update_custom_captions()

            # XP System: add time-based XP every turn (configurable, stored as hundredths)
            xp_per_turn = getattr(self.settings, "ai_xp_time_per_turn", 50) / 100.0
            self.add_xp(xp_per_turn, "time")

            # Decrement burst cooldown
            if self._burst_cooldown > 0:
                self._burst_cooldown -= 1

            # Decrement spam cooldown (after burst ends, ignore spam closes for 8 turns)
            if self._spam_cooldown > 0:
                self._spam_cooldown -= 1

            # Check behavior bonuses
            # Spam close detection: use configurable window
            spam_window = getattr(self.settings, "ai_spam_close_window", 5)
            now = time.time()
            recent = [t for t in self.behavior.close_times if now - t < spam_window]
            if len(recent) >= 5:
                # Skip spam detection during cooldown after burst ends
                if self._spam_cooldown > 0:
                    pass
                else:
                    current = self.state.corruption_level
                    threshold = get_xp_threshold(current, self.max_corruption_level,
                        mode=getattr(self.settings, "ai_xp_escalation_mode", "escalating"),
                        growth_factor=getattr(self.settings, "ai_xp_growth_factor", 12))
                    spam_pct = getattr(self.settings, "ai_xp_spam_close_pct", 20) / 100.0
                    spam_xp = max(int(threshold * spam_pct), 1)
                    self.add_xp(spam_xp, "spam close")
                # Spam closing → enable moving popups + TTS tease
                current_level = max(1, min(self.state.corruption_level, self.max_corruption_level))
                floor = self.corruption_floors[current_level]
                if self.settings.moving_chance < 5:
                    self.settings.moving_chance = min(10, max(5, floor["movingChance"]))
                    logging.info(f"Spam closing detected → movingChance = {self.settings.moving_chance}%")
                    # TTS tease via AI prompt (async, non-blocking)
                    if self.settings.ai_tts_enabled and not self._moving_speaking:
                        self._moving_speaking = True
                        Thread(target=self._generate_spam_tts, daemon=True).start()

                # Auto-trigger buttonless burst on spam close (configurable chance, independent of AI)
                if "buttonless" not in self._active_bursts and self._burst_cooldown <= 0:
                    burst_chance = getattr(self.settings, "ai_buttonless_burst_chance", 25)
                    burst_turns = getattr(self.settings, "ai_buttonless_burst_turns", BUTTONLESS_BURST_TURNS)
                    max_per_level = getattr(self.settings, "ai_buttonless_bursts_per_level", 1)
                    current_level = self.state.corruption_level
                    current_count = self._burst_counts.get(current_level, 0)
                    # -1 = unlimited, otherwise check count vs cap
                    if max_per_level == -1 or current_count < max_per_level:
                        if random.randint(1, 100) <= burst_chance:
                            self._active_bursts["buttonless"] = burst_turns
                            self._burst_counts[current_level] = current_count + 1
                            self.settings.buttonless = True
                            self.settings.clickthrough_enabled = True
                            self.settings.timeout_enabled = True
                            self._burst_cooldown = 10  # 10 turn cooldown before next burst
                            logging.info(f"Buttonless burst auto-triggered! ({burst_chance}% chance, {burst_turns} turns)")
                            if self.settings.ai_tts_enabled:
                                Thread(target=self._generate_burst_tts, args=("start", "Now the buttons are gone~"), daemon=True).start()
                        self.settings.moving_chance = min(10, max(5, floor["movingChance"]))

            # Forced View: auto-trigger based on frequency setting + time cap
            self._forced_view_turns_since_last += 1
            if self.settings.ai_forced_view_enabled and self._forced_view_turns_since_last >= self.settings.ai_forced_view_frequency:
                # Time-based cap: don't fire if not enough seconds have passed
                fv_min_interval = self.settings.ai_forced_view_min_interval or 20
                if time.time() - self._last_forced_view_time >= fv_min_interval:
                    self._forced_view_turns_since_last = 0
                    self._last_forced_view_time = time.time()
                    self._run_forced_view(root)
                    logging.info(f"AI forced view auto-triggered (every {self.settings.ai_forced_view_frequency} turns)")
            else:
                # Reset moving speech flag when not spam-closing
                self._moving_speaking = False

            if self.behavior.is_leaving_be:
                self.add_xp(XP_LEAVE_BE_BONUS, "leave-be")
            if self.behavior.idle_seconds >= 60:
                self.add_xp(XP_IDLE_BONUS, "idle")
                self.behavior.idle_seconds = 0

            # Detect mood changes for XP
            current_moods = set(self.pack.active_moods) if self.pack.active_moods else set()
            if current_moods != self._previous_moods:
                self.add_xp(XP_MOOD_CHANGE, "mood change")

            # Popup auto-timeout: enable when too many popups, disable when few
            popup_count = self.state.popup_number
            if popup_count >= POPUP_TIMEOUT_THRESHOLD:
                self.settings.timeout_enabled = True
                logging.info(f"Popup count {popup_count} ≥ {POPUP_TIMEOUT_THRESHOLD} → auto-timeout enabled")
            elif popup_count <= POPUP_TIMEOUT_CLEAR_THRESHOLD:
                # Only disable if not at a level that requires it
                current_level = max(1, min(self.state.corruption_level, self.max_corruption_level))
                if not self.corruption_floors[current_level]["timeoutPopups"]:
                    self.settings.timeout_enabled = False

            # Forced TTS — generates AI line every N turns
            self._check_forced_tts()

            # ─── Main AI call: skipped — level config handled by async _generate_level_config() ───\n                # Forced TTS and forced view handle personality/voice lines independently
                # Level config is generated once per level by _generate_level_config() async thread

            # Detect mood changes and log
            current_moods = set(self.pack.active_moods) if self.pack.active_moods else set()
            if current_moods != self._previous_moods:
                added = current_moods - self._previous_moods
                removed = self._previous_moods - current_moods
                if added or removed:
                    logging.info(f"AI mood change: {removed} → {added}, active: {current_moods}")
                self._previous_moods = current_moods
        finally:
            self._ai_turn_lock.release()

    def set_last_displayed_image(self, image_name: str) -> None:
        """Set the last displayed image for vision analysis."""
        self._last_displayed_image = image_name
