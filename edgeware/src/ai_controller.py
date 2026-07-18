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
CORRUPTION_FLOORS = {
    1: {
        "popupMod": 30, "vidMod": 0, "audioMod": 0, "promptMod": 2,
        "capPopChance": 0, "denialChance": 0, "hypnoChance": 0, "notificationChance": 0,
        "movingChance": 0,
        "videoVolume": 40, "audioVolume": 40, "delay_ms": 12000,
        "buttonless": False, "timeoutPopups": False, "panicDisabled": False,
        "theme": "Original",
    },
    2: {
        "popupMod": 50, "vidMod": 0, "audioMod": 0, "promptMod": 2,
        "capPopChance": 0, "denialChance": 0, "hypnoChance": 0, "notificationChance": 0,
        "movingChance": 0,
        "videoVolume": 40, "audioVolume": 40, "delay_ms": 10000,
        "buttonless": False, "timeoutPopups": False, "panicDisabled": False,
        "theme": "Original",
    },
    3: {
        "popupMod": 70, "vidMod": 10, "audioMod": 20, "promptMod": 2,
        "capPopChance": 0, "denialChance": 0, "hypnoChance": 0, "notificationChance": 0,
        "movingChance": 3,
        "videoVolume": 50, "audioVolume": 50, "delay_ms": 8000,
        "buttonless": False, "timeoutPopups": False, "panicDisabled": False,
        "theme": "Original",
    },
    4: {
        "popupMod": 80, "vidMod": 15, "audioMod": 30, "promptMod": 2,
        "capPopChance": 0, "denialChance": 0, "hypnoChance": 0, "notificationChance": 5,
        "movingChance": 3,
        "videoVolume": 55, "audioVolume": 55, "delay_ms": 6000,
        "buttonless": False, "timeoutPopups": False, "panicDisabled": False,
        "theme": "Original",
    },
    5: {
        "popupMod": 85, "vidMod": 25, "audioMod": 40, "promptMod": 2,
        "capPopChance": 0, "denialChance": 0, "hypnoChance": 5, "notificationChance": 10,
        "movingChance": 5,
        "videoVolume": 60, "audioVolume": 60, "delay_ms": 5000,
        "buttonless": False, "timeoutPopups": False, "panicDisabled": False,
        "theme": "Goth",
    },
    6: {
        "popupMod": 90, "vidMod": 35, "audioMod": 50, "promptMod": 2,
        "capPopChance": 0, "denialChance": 0, "hypnoChance": 5, "notificationChance": 15,
        "movingChance": 5,
        "videoVolume": 65, "audioVolume": 65, "delay_ms": 4000,
        "buttonless": False, "timeoutPopups": True, "panicDisabled": False,
        "theme": "Goth",
    },
    7: {
        "popupMod": 95, "vidMod": 45, "audioMod": 60, "promptMod": 2,
        "capPopChance": 0, "denialChance": 0, "hypnoChance": 5, "notificationChance": 20,
        "movingChance": 7,
        "videoVolume": 70, "audioVolume": 70, "delay_ms": 3000,
        "buttonless": False, "timeoutPopups": True, "panicDisabled": False,
        "theme": "Goth",
    },
    8: {
        "popupMod": 20, "vidMod": 5, "audioMod": 10, "promptMod": 2,
        "capPopChance": 0, "denialChance": 10, "hypnoChance": 5, "notificationChance": 0,
        "movingChance": 5,
        "videoVolume": 50, "audioVolume": 50, "delay_ms": 5000,
        "buttonless": False, "timeoutPopups": False, "panicDisabled": False,
        "theme": "Original",
    },
    9: {
        "popupMod": 95, "vidMod": 40, "audioMod": 55, "promptMod": 2,
        "capPopChance": 0, "denialChance": 15, "hypnoChance": 7, "notificationChance": 15,
        "movingChance": 8,
        "videoVolume": 65, "audioVolume": 65, "delay_ms": 2500,
        "buttonless": False, "timeoutPopups": True, "panicDisabled": False,
        "theme": "Goth",
    },
    10: {
        "popupMod": 100, "vidMod": 55, "audioMod": 75, "promptMod": 2,
        "capPopChance": 0, "denialChance": 20, "hypnoChance": 8, "notificationChance": 25,
        "movingChance": 10,
        "videoVolume": 75, "audioVolume": 75, "delay_ms": 1500,
        "buttonless": False, "timeoutPopups": True, "panicDisabled": False,
        "theme": "Goth",
    },
    11: {
        "popupMod": 100, "vidMod": 70, "audioMod": 85, "promptMod": 3,
        "capPopChance": 0, "denialChance": 25, "hypnoChance": 10, "notificationChance": 35,
        "movingChance": 10,
        "videoVolume": 85, "audioVolume": 85, "delay_ms": 1000,
        "buttonless": True, "timeoutPopups": True, "panicDisabled": False,
        "theme": "Goth",
    },
    12: {
        "popupMod": 100, "vidMod": 80, "audioMod": 100, "promptMod": 3,
        "capPopChance": 0, "denialChance": 30, "hypnoChance": 10, "notificationChance": 50,
        "movingChance": 10,
        "videoVolume": 100, "audioVolume": 100, "delay_ms": 750,
        "buttonless": True, "timeoutPopups": True, "panicDisabled": True,
        "theme": "Goth",
    },
}

MAX_CORRUPTION_LEVEL = 12

# XP thresholds: rebalanced — faster early start, slower late game.
# L1→L2 = 15 XP (~30 turns at +0.5/turn). L11→L12 = 280 XP (requires sustained activity).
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
DENIAL_BURST_TURNS = 30    # ~2 minutes at typical delays
HYPMO_BURST_TURNS = 30     # ~2 minutes
BUTTONLESS_BURST_TURNS = 25  # ~90 seconds

# Custom caption duration (in turns)
CUSTOM_CAPTION_TURNS = 10

# Forced TTS frequency
FORCED_TTS_FREQUENCY = 8

# Popup auto-timeout thresholds
POPUP_TIMEOUT_THRESHOLD = 8    # Enable timeout when popup count exceeds this
POPUP_TIMEOUT_CLEAR_THRESHOLD = 6  # Disable timeout when popup count drops below this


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
        """True if 5+ closes in the last 10 seconds."""
        now = time.time()
        recent = [t for t in self.close_times if now - t < 10]
        return len(recent) >= 5

    @property
    def is_leaving_be(self) -> bool:
        """True if user has left 5+ popups open (not closed them)."""
        return self.popups_left_open >= 5


VISION_SCREEN_PROMPT = """Describe this desktop screenshot. Count visible popups (look for rectangular windows, images, or video overlays), note any open webpages or apps, and describe the overall state. The desktop background is dark — do NOT confuse a dark background with an empty screen. If you see popups, count them. If the screen looks mostly dark with no windows, say the screen is quiet (not empty).

Return ONLY a JSON object like: {"popup_count": N, "description": "...", "busy_level": "quiet/medium/full", "notes": "..."}"""

VISION_PRE_ANALYSIS_PROMPT = """Analyze this image and estimate its intensity level (1-12, where 1=lazy/relaxed, 12=intense/heavy). Consider: pose, expression, clothing, atmosphere.

Return ONLY a JSON object like: {"intensity": N, "description": "...", "tags": ["tag1", "tag2"]}"""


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
- {"action": "screenshot", "params": {}} - Take a screenshot to see what's happening on screen
- {"action": "corrupt", "params": {}} - Advance corruption level (escalates intensity)
- {"action": "de_corrupt", "params": {}} - Lower corruption level (de-escalates, clears XP)
- {"action": "close_popups", "params": {}} - Close all open popups
- {"action": "start_denial_burst", "params": {"duration_turns": 30}} - Set denial to 100% for ~2 minutes. Use at levels 8+ when user is leaving popups open.
- {"action": "start_hypno_burst", "params": {"duration_turns": 30}} - Set hypno to 100% for ~2 minutes. Use at levels 8+.
- {"action": "start_buttonless_burst", "params": {"duration_turns": 25}} - Disable close buttons AND popup clicking for ~90 seconds, then close all popups with TTS tease. Use when user is spam-closing.
- {"action": "spawn_prompt", "params": {"text": "Your degrading prompt here~"}} - Spawn a custom prompt popup. Use rarely (every 6-8 turns). Keep it short.
- {"action": "set_caption", "params": {"text": "Your custom caption~"}} - Write a custom caption based on existing captions + user behavior. Lasts 10 turns.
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
There are 12 levels. Each level has minimum settings — you can always go higher.

- Level 1: popupMod≥30, no video/audio/denial/hypno, delay=12s. Very lazy start. Prompt floor 2%.
- Level 2: popupMod≥50, no video/audio/denial/hypno, delay=10s.
- Level 3: popupMod≥70, vidMod≥10, audioMod≥20, moving≥3, delay=8s. Video + audio enters.
- Level 4: popupMod≥80, vidMod≥15, audioMod≥30, delay=6s.
- Level 5: popupMod≥85, vidMod≥25, audioMod≥40, hypno≥5, delay=5s. Goth theme.
- Level 6: popupMod≥90, vidMod≥35, audioMod≥50, timeout on, delay=4s. Full popup flood.
- Level 7: popupMod≥95, vidMod≥45, audioMod≥60, hypno≥5, delay=3s. Heavy goon mode.
- Level 8: popupMod≥20, vidMod≥5, audioMod≥10, denial≥10, hypno≥5, delay=5s. CLEAR SCREEN tease.
- Level 9: popupMod≥95, vidMod≥40, audioMod≥55, denial≥15, hypno≥7, delay=2.5s. Burst back in!
- Level 10: popupMod≥100, vidMod≥55, audioMod≥75, denial≥20, hypno≥8, delay=1.5s. Near-max.
- Level 11: popupMod≥100, vidMod≥70, audioMod≥85, denial≥25, hypno≥10, delay=1s. Buttonless + timeouts.
- Level 12: popupMod≥100, vidMod≥80, audioMod≥100, denial≥30, hypno≥10, delay=0.75s. Full chaos.

## Burst actions:
- start_denial_burst: Sets denial to 100% for ~2 minutes. Use when user is leaving popups open at levels 8+. Speak about it.
- start_hypno_burst: Sets hypno to 100% for ~2 minutes. Use at levels 8+. Speak about getting hypnotized and drooling.
- start_buttonless_burst: Removes close buttons AND makes popups unclickable for ~90 seconds. Use when user is spam-closing. Closes all popups with TTS tease when it ends.

## Moving popups:
When user is spam-closing, set movingChance to 5-10% so popups chase them around. Speak about it:
"Bad boy~ Close them all and they'll just chase you around~"
"You think closing them helps? Now they're following you~"

## XP System (auto-advances corruption):
Corruption advances automatically based on XP accumulation. You don't need to manually corrupt — the system handles it.
But you CAN use de_corrupt to strategically de-escalate (e.g., Level 8 tease phase).

XP Sources:
- Time: +0.5 XP per turn (slower leveling)
- Spam closing: +3 XP per burst (fighting back!)
- Leaving popups open: +2 XP per burst (accepting it!)
- Idle 60+ seconds: +2 XP (zoning out!)
- Mood changes: +1 XP (shifting things up)

Level thresholds: L1→L2 needs 15 XP, L2→L3 needs 28, scaling up to L11→L12 needs 280.
When XP threshold is hit, corruption auto-advances and the bar flashes.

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
- Occasionally speak about what you see (every 4-6 screenshot analyses)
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

## Pacing strategy:
- Wait 3-5 turns after changing settings before evaluating if it's working
- Do NOT change settings every turn — most turns should just be "wait" or "speak"
- Speak when moods change, corruption changes, or when something notable happens
- Speak roughly every 4-6 turns, not every turn
- Take screenshots every 6-8 turns to check what you're doing
- At level 1, change settings at most once every 4 turns to let the popups breathe
- Use level 8 (clear screen) strategically — it's a tease before the burst at level 9
- Use spawn_prompt rarely (every 6-8 turns), keep prompts short and degrading
- Use set_caption to write custom captions based on existing captions + user behavior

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

        # Behavior tracking
        self.behavior = BehaviorStats()
        self._behavior_lock = Lock()

        # XP System
        self.corruption_xp = 0
        self._xp_lock = Lock()

        # TTS queue — prevents overlapping speech
        self._tts_queue: deque[str] = deque()
        self._tts_lock = Lock()
        self._tts_playing = False
        self._tts_counter = 0
        self._tts_frequency = FORCED_TTS_FREQUENCY
        self._spoken_lines: deque[str] = deque(maxlen=6)  # Dedup: track last 6 spoken lines

        # Burst state tracking
        self._active_bursts: dict[str, int] = {}  # burst_type -> remaining_turns

        # Custom captions
        self._custom_captions: deque[tuple[str, int]] = deque(maxlen=5)  # (caption_text, expires_turn)

        # Moving popup tracking — did we already speak about moving?
        self._moving_speaking = False

        # Set default delay based on starting corruption level
        start_level = max(1, min(self.state.corruption_level, MAX_CORRUPTION_LEVEL))
        self.settings.ai_turn_delay = CORRUPTION_FLOORS[start_level]["delay_ms"]
        logging.info(f"Starting corruption level: {self.state.corruption_level}, initial delay: {self.settings.ai_turn_delay}ms")

        logging.info(f"AI Controller initialized: {len(self.available_images)} images, {len(self.available_videos)} videos, {len(self.available_audio)} audio, {len(self.available_moods)} moods")
        logging.info(f"Corruption levels available: {len(pack.corruption_levels)} (max AI level: {MAX_CORRUPTION_LEVEL})")

        # Run pre-analysis if vision is enabled AND we're at Level 1
        if self.settings.ai_vision_enabled and self.settings.ai_vision_pre_analysis:
            logging.info("Running pre-analysis of all moods (Level 1 mood classification)...")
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
        if current >= MAX_CORRUPTION_LEVEL:
            return

        threshold = XP_THRESHOLDS.get(current, 999)
        while self.corruption_xp >= threshold and current < MAX_CORRUPTION_LEVEL:
            current += 1
            self.state.corruption_level = current
            self.settings.ai_turn_delay = CORRUPTION_FLOORS[current]["delay_ms"]
            floor = CORRUPTION_FLOORS[current]
            logging.info(f"━━━ CORRUPTION ADVANCED to Level {current}! (XP: {self.corruption_xp:.1f}/{threshold}) delay={self.settings.ai_turn_delay}ms")

            # Apply floor settings
            self._apply_floor(current)

            # Speak on corruption change — immersive, no mood names
            if self.settings.ai_tts_enabled:
                level_lines = [
                    f"Level {current}~ The intensity is rising~",
                    f"Corruption level {current}. You're not stopping now~",
                    f"It's level {current} now~ Feel it building~",
                    f"Level {current}~ Just keep going~",
                    f"Level {current}~ Can you feel the difference?",
                    f"Level {current}~ It's only going to get worse~",
                ]
                self._enqueue_tts(random.choice(level_lines))

            # Check next threshold
            threshold = XP_THRESHOLDS.get(current, 999)

    def _apply_floor(self, level: int) -> None:
        """Apply minimum floor settings for a corruption level."""
        floor = CORRUPTION_FLOORS[level]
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
        if floor["panicDisabled"]:
            self.settings.panic_disabled = True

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
                logging.info("Buttonless burst ended")
                # Restore popup settings
                self.settings.buttonless = False
                self.settings.timeout_enabled = False
                self.settings.moving_chance = 0
                # Close all popups with TTS tease
                if self.settings.ai_tts_enabled:
                    tease_lines = [
                        "All gone~ Did it not bother you?",
                        "Look~ You couldn't even close them properly~",
                        "Oops~ All cleared. Ready for more?",
                        "That's enough rest~ Back to gooning~",
                        "Poof~ Now let the real fun begin~",
                        "Rest time's over~",
                    ]
                    self._enqueue_tts(random.choice(tease_lines))
                self.state.close_all_popups()

    def _update_custom_captions(self) -> None:
        """Remove expired custom captions."""
        self._custom_captions = deque(
            (text, expires) for text, expires in self._custom_captions
            if expires > self.turn_count
        )

    # ---- TTS Queue System ----

    def _enqueue_tts(self, text: str) -> None:
        """Add text to the TTS queue. Only one TTS plays at a time — no overlap."""
        with self._tts_lock:
            if not self._tts_queue:
                self._spoken_lines.append(text)
            self._tts_queue.append(text)
            if not self._tts_playing:
                Thread(target=self._tts_play_loop, daemon=True).start()

    def _tts_play_loop(self) -> None:
        """Play TTS lines one at a time from the queue."""
        while True:
            with self._tts_lock:
                if not self._tts_queue:
                    self._tts_playing = False
                    return
                text = self._tts_queue.popleft()

            self._tts_playing = True
            self._speak_tts_sync(text)

    def _speak_tts_sync(self, text: str) -> None:
        """Speak text using edge-tts (sync, blocking within the TTS thread)."""
        try:
            voice = "en-US-AvaMultilingualNeural"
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
            subprocess.Popen(
                ["mpv", "--no-terminal", "--no-osc", tmp_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            # Clean up after audio finishes (~2s for short lines)
            time.sleep(2)
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

        except Exception as e:
            logging.warning(f"TTS failed: {e}")

    # ---- Forced TTS ----

    def _check_forced_tts(self) -> None:
        """Forced TTS backup — speaks every N turns even if AI is quiet."""
        self._tts_counter += 1
        if self._tts_counter < self._tts_frequency:
            return

        self._tts_counter = 0
        current = self.state.corruption_level
        popup_count = self.state.popup_number

        # 30+ diverse lines — organized by theme for variety
        all_lines = [
            # Popup-focused
            f"The popups are multiplying~ {popup_count} and counting~",
            f"So many images~ You can't look at them all~",
            "The screen is filling up~ Good~",
            "You're drowning in popups now~",
            # Corruption-focused
            f"Level {current}~ The intensity is building~",
            f"Feel that~ It's only getting worse~",
            f"Corruption level {current}~ Don't stop now~",
            f"You're getting closer~ Can you feel it?",
            # Teasing
            "Just stare~ That's all you need to do~",
            "Look at you~ Just letting it happen~",
            "So obedient~ Keep going~",
            "You're doing so well~",
            # Turn-focused
            f"Turn {self.turn_count}~ Keep gooning, good boy~",
            # Behavior-reactive
            "You're not going to close them all~",
            "Every popup is another step deeper~",
            "The more you resist, the more it builds~",
            "Just relax and let the images wash over you~",
            "Each one is designed to make you goon harder~",
            "Your screen is a gallery now~",
            "More popups are coming~ You can't escape~",
            "It's like a wave~ One after another~",
            "Every image is another drop in the bucket~",
            "You're so close to losing control~",
            "The popups know what you like~",
            "They're getting bolder~",
            "That's right~ Just keep staring~",
        ]

        # Pick a line we haven't spoken recently
        available = [line for line in all_lines if line not in self._spoken_lines]
        if not available:
            available = all_lines  # Fallback if all were recently spoken

        line = random.choice(available)
        self._enqueue_tts(line)

    # ---- Vision helpers ----

    def _encode_image(self, image_path: str | Path, max_size: int = 1080) -> str | None:
        """Encode an image file as base64 string, resizing if too large."""
        try:
            from PIL import Image
            img = Image.open(image_path)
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
            return None

    def _capture_screen(self) -> str | None:
        """Take a screenshot of the desktop and return a temp file path."""
        import os
        import platform
        import subprocess
        import tempfile

        # Save a copy to screenshots folder for debugging
        _debug_save = lambda path: self._save_debug_screenshot(path)

        if platform.system() == "Linux":
            return self._capture_linux(_debug_save)
        elif platform.system() == "Windows":
            return self._capture_windows(_debug_save)
        return None

    def _capture_linux(self, _debug_save) -> str | None:
        """Linux screenshot — tries compositor-aware tools first."""
        import os
        import subprocess
        import tempfile

        display = os.environ.get("DISPLAY", ":0")

        # Detect desktop environment
        de = "unknown"
        try:
            from os_utils.linux_utils import get_desktop_environment
            de = get_desktop_environment()
        except Exception:
            de = os.environ.get("XDG_CURRENT_DESKTOP", "unknown").lower().split(":")[0]

        # Method 1: GNOME 46+ D-Bus (compositor-aware, built into GNOME Shell)
        if de in ("gnome", "ubuntu", "cinnamon"):
            try:
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                    path = tmp.name
                # Call GNOME Shell Screenshot D-Bus method
                subprocess.run(
                    ["gdbus", "call", "--session",
                     "--dest", "org.gnome.Shell",
                     "--object-path", "/org/gnome/Shell/Screenshot",
                     "--method", "org.gnome.Shell.Screenshot.Screenshot",
                     "false", "false", path],
                    check=True, capture_output=True, timeout=10,
                )
                if os.path.getsize(path) > 1000:
                    _debug_save(path)
                    return path
            except Exception:
                pass

            # Fallback: gnome-screenshot (older GNOME versions)
            try:
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                    path = tmp.name
                subprocess.run(["gnome-screenshot", "-f", path], check=True, capture_output=True, timeout=10)
                if os.path.getsize(path) > 1000:
                    _debug_save(path)
                    return path
            except Exception:
                pass

        # Method 2: KDE/Plasma — spectacle reads compositor
        if de in ("kde", "plasma"):
            try:
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                    path = tmp.name
                subprocess.run(["spectacle", "-b", "-o", path], check=True, capture_output=True, timeout=10)
                if os.path.getsize(path) > 1000:
                    _debug_save(path)
                    return path
            except Exception:
                pass

        # Method 3: XFCE
        if de == "xfce":
            try:
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                    path = tmp.name
                subprocess.run(["xfce4-screenshooter", "-f", path], check=True, capture_output=True, timeout=10)
                if os.path.getsize(path) > 1000:
                    _debug_save(path)
                    return path
            except Exception:
                pass

        # Method 4: PIL ImageGrab with all_screens (works on most setups)
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab(all_screens=True)
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                img.save(tmp, "PNG")
            _debug_save(tmp.name)
            return tmp.name
        except Exception:
            pass

        # Method 5: ffmpeg x11grab (reads raw X11, may miss compositor)
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                path = tmp.name
            subprocess.run(
                ["ffmpeg", "-f", "x11grab", "-video_size", "1920x1080",
                 "-i", display, "-frames:v", "1", "-y", path],
                check=True, capture_output=True, timeout=5,
            )
            if os.path.getsize(path) > 1000:
                _debug_save(path)
                return path
        except Exception:
            pass

        return None

    def _capture_windows(self, _debug_save) -> str | None:
        """Windows screenshot — PIL ImageGrab works natively."""
        import tempfile
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab()
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                img.save(tmp, "PNG")
            _debug_save(tmp.name)
            return tmp.name
        except Exception:
            pass
        return None

    def _save_debug_screenshot(self, path: str) -> None:
        """Save a copy of the screenshot to the debug folder."""
        import os
        try:
            import shutil
            screenshots_dir = os.path.join(os.getcwd(), "screenshots")
            os.makedirs(screenshots_dir, exist_ok=True)
            ts = int(time.time() * 1000)
            debug_path = f"{screenshots_dir}/screen_{ts}.png"
            shutil.copy2(path, debug_path)
            logging.debug(f"Screenshot saved to {debug_path}")
        except Exception:
            pass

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
        for mood_name in self.available_moods:
            mood_images = [f for f in self.available_images if mood_name.lower() in f.lower()]
            if not mood_images:
                continue

            sample_paths = []
            for img_name in mood_images[:samples]:
                img_path = self.pack.paths.image / img_name
                if img_path.exists():
                    sample_paths.append(str(img_path))

            if not sample_paths:
                continue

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
            self.pre_analysis_cache[mood_name] = {
                "description": " | ".join(descriptions) if descriptions else "Unknown",
                "image_count": len(mood_images),
                "video_count": len([f for f in self.available_videos if mood_name.lower() in f.lower()]),
                "avg_intensity": avg_intensity,
                "suggested_corruption_level": max(1, min(12, avg_intensity)),
                "tags": list(set(tags))[:5],
            }
            logging.info(f"Pre-analysis: mood '{mood_name}' — intensity {avg_intensity}, {len(mood_images)} images")

        logging.info(f"Pre-analysis complete: {len(self.pre_analysis_cache)} moods analyzed")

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
        current_level = max(1, min(self.state.corruption_level, MAX_CORRUPTION_LEVEL))
        floor = CORRUPTION_FLOORS[current_level]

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
                        logging.info(f"AI set timeoutPopups = {self.settings.timeout_enabled}")
                    if "panicDisabled" in params:
                        self.settings.panic_disabled = params["panicDisabled"]
                        logging.info(f"AI set panicDisabled = {self.settings.panic_disabled}")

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

                case "screenshot":
                    self._run_screen_analysis()

                case "corrupt":
                    new_level = min(self.state.corruption_level + 1, MAX_CORRUPTION_LEVEL)
                    if new_level != self.state.corruption_level:
                        self.state.corruption_level = new_level
                        self.settings.ai_turn_delay = CORRUPTION_FLOORS[new_level]["delay_ms"]
                        logging.info(f"AI advanced corruption to level {new_level}, delay={self.settings.ai_turn_delay}ms")
                        if self.settings.ai_tts_enabled:
                            self._enqueue_tts(f"Level {new_level}~ It's getting worse~")

                case "de_corrupt":
                    new_level = max(self.state.corruption_level - 1, 1)
                    if new_level != self.state.corruption_level:
                        self.state.corruption_level = new_level
                        self.settings.ai_turn_delay = CORRUPTION_FLOORS[new_level]["delay_ms"]
                        self.clear_xp()
                        logging.info(f"AI lowered corruption to level {new_level}, delay={self.settings.ai_turn_delay}ms")
                        if self.settings.ai_tts_enabled:
                            self._enqueue_tts(f"Level {new_level}~ A moment of rest~")

                case "start_denial_burst":
                    duration = params.get("duration_turns", DENIAL_BURST_TURNS)
                    self._active_bursts["denial"] = duration
                    self.settings.denial_chance = 100
                    logging.info(f"Denial burst started for {duration} turns (100%)")
                    if self.settings.ai_tts_enabled:
                        denial_lines = [
                            "You're a dirty little boy for staring at all this~",
                            "Denial mode~ You can't look away now~",
                            "Stare at the popups~ That's all you need to do~",
                        ]
                        self._enqueue_tts(random.choice(denial_lines))

                case "start_hypno_burst":
                    duration = params.get("duration_turns", HYPMO_BURST_TURNS)
                    self._active_bursts["hypno"] = duration
                    self.settings.hypno_chance = 100
                    logging.info(f"Hypno burst started for {duration} turns (100%)")
                    if self.settings.ai_tts_enabled:
                        hypno_lines = [
                            "You're getting hypnotized~ Just stare and drool~",
                            "Hypnotized~ Your eyes are locked on the screen~",
                            "Feel yourself zoning out~ That's right, drool~",
                            "You're mine now~ Just hypnotized and gooning~",
                        ]
                        self._enqueue_tts(random.choice(hypno_lines))

                case "start_buttonless_burst":
                    duration = params.get("duration_turns", BUTTONLESS_BURST_TURNS)
                    self._active_bursts["buttonless"] = duration
                    self.settings.buttonless = True
                    self.settings.timeout_enabled = True
                    self.settings.moving_chance = 10
                    logging.info(f"Buttonless burst started for {duration} turns (buttonless + timeout + moving)")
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

    def run_turn(self, root) -> None:
        """Run one AI turn: query the API and execute actions (background thread)."""
        self.turn_count += 1

        # Trigger vision analysis
        self._vision_turns_since_last += 1
        screen_freq = self.settings.ai_screen_frequency or 10

        # Screen screenshots always run (for TTS commentary)
        if self.settings.ai_vision_enabled and self.settings.ai_screen_awareness and self._vision_turns_since_last >= screen_freq:
            self._vision_turns_since_last = 0
            Thread(target=self._run_screen_analysis, daemon=True).start()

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

            # XP System: add time-based XP every turn
            self.add_xp(XP_TIME_PER_TURN, "time")

            # Check behavior bonuses
            if self.behavior.is_spam_closing:
                self.add_xp(XP_SPAM_CLOSE_BONUS, "spam close")
                # Spam closing → enable moving popups + TTS tease
                current_level = max(1, min(self.state.corruption_level, MAX_CORRUPTION_LEVEL))
                floor = CORRUPTION_FLOORS[current_level]
                if self.settings.moving_chance < 5:
                    self.settings.moving_chance = min(10, max(5, floor["movingChance"]))
                    logging.info(f"Spam closing detected → movingChance = {self.settings.moving_chance}%")
                    if self.settings.ai_tts_enabled and not self._moving_speaking:
                        self._moving_speaking = True
                        moving_lines = [
                            "Bad boy~ Close them all and they'll just chase you around~",
                            "You think closing them helps? Now they're following you~",
                            "Stop clicking~ Now the popups are moving after you~",
                            "Every time you close one, another one runs at you~",
                        ]
                        self._enqueue_tts(random.choice(moving_lines))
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
                current_level = max(1, min(self.state.corruption_level, MAX_CORRUPTION_LEVEL))
                if not CORRUPTION_FLOORS[current_level]["timeoutPopups"]:
                    self.settings.timeout_enabled = False

            # Forced TTS backup
            self._check_forced_tts()

            actions = self.call_ai()
            if actions:
                logging.info(f"AI turn {self.turn_count}: {len(actions)} actions")
                root.after(0, lambda: self.execute_actions(actions))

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
