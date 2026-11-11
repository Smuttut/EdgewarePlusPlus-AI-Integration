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
import os
import random
import re
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event, Lock, RLock, Thread
from typing import Any

import urllib.error
import urllib.request
from config.settings import Settings
from config.themes import THEMES
from pack import Pack
from pack.data import CorruptionLevel, MoodSet
from state import State


@dataclass
class _PendingTts:
    """A line of TTS text waiting for the synth producer to process it."""
    text: str
    tag: str = "ai"
    first_message: bool = False
    priority: bool = False      # Stage 2: jump the queue (burst start/end)
    on_play: Any = None         # Stage 2: fire when playback starts (player thread)
    on_done: Any = None         # Stage 2: fire when playback finishes (reserved)
    epoch: int = 0              # L60: generation epoch — invalid if a level-up flush bumped it


@dataclass
class _ReadyTts:
    """A finished TTS audio file waiting for the player to play it."""
    tag: str
    file_path: str
    first_message: bool = False
    priority: bool = False      # Stage 2: carried through — appendleft into _ready
    on_play: Any = None         # Stage 2: fired by the player before playback
    on_done: Any = None         # Stage 2: fired by the player after playback
    epoch: int = 0              # L60: inherits the pending line's generation epoch




# Corruption system is 1-indexed (1-12). Values are MINIMUM FLOORS — AI can go higher.
# Delay is the primary throttle. Mimics Addi pack arc: lazy → flood → heavy → clear → burst → chaos
# Denial: 0% for L1-7, 10%+ for L8+. Hypno: 0% for L1-7, 5-10% for L8-12.
# movingChance: max 10%, used to make popups chase the user when they close too many.
# timeoutPopups: enabled dynamically when popup count gets high to prevent lag.

# Dynamic corruption floors — generated at startup based on mood count + pre-analysis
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
    prompt_start = getattr(settings, "ai_corruption_prompt_start", 2)
    prompt_end = getattr(settings, "ai_corruption_prompt_end", 3)
    subliminal_start = getattr(settings, "ai_corruption_subliminal_start", 0)
    subliminal_end = getattr(settings, "ai_corruption_subliminal_end", 0)
    notif_start = getattr(settings, "ai_corruption_notification_start", 0)
    moving_start = getattr(settings, "ai_corruption_moving_start", 0)
    special_start_offset = getattr(settings, "ai_corruption_special_start_offset", 2)

    if not pre_analysis_cache:
        # Fallback to minimal floors if no pre-analysis data
        return {
            1: {
                "popupMod": popup_start, "vidMod": vid_start, "audioMod": audio_start, "promptMod": prompt_start,
                "capPopChance": subliminal_start, "denialChance": 0, "hypnoChance": 0, "notificationChance": notif_start,
                "movingChance": moving_start,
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

    # Mixed-level pools: ever-growing, proportional by type, RANDOM entry order
    # (must not replay the solo weak->strong escalation). Shuffled once per
    # generation — fresh each run, stable within a run (like the special-level
    # re-roll). Prefixes of each list => monotonic growth, nothing ever
    # dropped, and the final mixed level holds EVERY mood.
    nonvisual_order = list(audio_only_moods)
    random.shuffle(nonvisual_order)
    visual_order = list(visual_moods)
    random.shuffle(visual_order)

    # Total levels: visual_mood_count (single) + extra (mixed) = 2x visual_mood_count
    total_levels = max(min_levels, min(mood_count * 2, max_levels))
    mixed_start = mood_count + 1
    mixed_count = total_levels - mood_count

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
        prompt_mod = int(prompt_start + progress * (prompt_end - prompt_start))
        subliminal_mod = int(subliminal_start + progress * (subliminal_end - subliminal_start))
        denial_c = 0     # 0 for normal levels — only special levels activate denial
        hypno_c = normal_hypno_cap  # configurable cap for normal levels
        notification_chance = int(notif_start + progress * (notif_cap - notif_start))
        moving_chance = int(moving_start + progress * (moving_cap - moving_start))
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
            # Mixed level — ever-growing pools (proportional by type, random
            # entry order). Non-visual moods (is_audio_only: no images/videos)
            # can't carry a level alone, so at least one visual mood is always
            # present; the pool grows until the final mixed level holds
            # EVERY mood. Nothing is ever dropped.
            i = level - mixed_start + 1  # 1-based index into mixed levels
            k_vis = min(len(visual_order),
                        (i * len(visual_order) + mixed_count - 1) // mixed_count)
            k_nv = min(len(nonvisual_order),
                       (i * len(nonvisual_order) + mixed_count - 1) // mixed_count)
            active_moods = visual_order[:k_vis] + nonvisual_order[:k_nv]

        # --- Theme ---
        theme = "Original"

        # --- Burst settings available earlier ---
        buttonless = level >= total_levels * 0.7  # Last 30% of levels
        panic_disabled = level >= total_levels * 0.85  # Last 15% of levels

        floors[level] = {
            "popupMod": popup_mod,
            "vidMod": vid_mod,
            "audioMod": audio_mod,
            "promptMod": prompt_mod,
            "capPopChance": subliminal_mod,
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

    # Log special level placement with an accurate reason for any missing one:
    # "no room" only when the eligible range was empty, otherwise the % roll failed.
    parts = []
    if denial_level:
        parts.append(f"denial@{denial_level}")
    else:
        parts.append(f"denial ({'no room' if not denial_eligible else 'failed roll'})")
    if hypno_level:
        parts.append(f"hypno@{hypno_level}")
    else:
        parts.append(f"hypno ({'no room' if not hypno_eligible else 'failed roll'})")

    if denial_level or hypno_level:
        logging.info(f"Dynamic floors: {total_levels} levels ({mood_count} single + {total_levels - mood_count} mixed, {', '.join(parts)})")
    else:
        logging.info(f"Dynamic floors: {total_levels} levels ({mood_count} single + {total_levels - mood_count} mixed, no special levels — {', '.join(parts)})")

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

# XP Sources per turn
XP_LEAVE_BE_BONUS = 0.5
XP_IDLE_BONUS = 2
XP_MOOD_CHANGE = 1

# Burst durations (in turns, assuming ~3-5s per turn)
BUTTONLESS_BURST_TURNS = 15  # ~45 seconds (configurable via ai_buttonless_burst_turns)

# Custom caption duration (in turns)

# Forced TTS frequency (default, overridden by config ai_forced_tts_frequency)
FORCED_TTS_FREQUENCY = 8

# Max completion tokens for single-line TTS/caption generation. 100 was the
# length of the JSON cliff: a long line (especially Goon-style verbose task
# cards) hit finish_reason="length" mid-JSON and the lenient parser handed
# the raw fragment to TTS. 700 comfortably closes every single-line {"text"}
# task with margin AND fits the level caption pool: 10 captions x ~12 words +
# the array wrapper. It is shared across all single-line tasks as a safety net.
TTS_LINE_MAX_TOKENS = 700

# Popup auto-timeout thresholds
POPUP_TIMEOUT_THRESHOLD = 20    # Enable timeout when popup count exceeds this
POPUP_TIMEOUT_CLEAR_THRESHOLD = 15  # Disable timeout when popup count drops below this


# Behavior tracking: how many popups the user closes vs leaves alone
@dataclass
class BehaviorStats:
    """Tracks user interaction patterns for corruption influence."""
    popups_closed: int = 0
    popups_left_open: int = 0  # popups that were left for 30+ seconds
    leave_streak: int = 0  # L66: ignored popups since the last USER close (drip gate; resets on any user close)
    idle_seconds: int = 0
    close_times: list[float] = field(default_factory=list)  # timestamps of recent closes
    last_active: float = field(default_factory=time.time)  # last user close (idle clock)

    @property
    def close_rate(self) -> float:
        """Share of popups actually dismissed: closed / (closed + left-open 30s+). 0.0-1.0."""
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
        """True if user has left 5+ popups open since their last close (L66: streak, not cumulative)."""
        return self.leave_streak >= 5


VISION_PRE_ANALYSIS_PROMPT = """Analyze this image and rate its sexual explicitness on a 1-20 scale. Judge by what is shown, not by pose energy:
{bands}
Use the full 1-20 range — don't cluster in the middle of a band.

This image belongs to the "{mood_name}" mood — the mood name hints at what this mood is about; look for that if you see it, but judge what you actually see.

Describe it the way a porn description would: raw explicit terms (pussy, tits, cock, cunt, ass, cum, fur, perky, jizz, etc.) for what is shown — the body parts, the acts/positions, the fetish elements, the subject type (2D/anime girls, furry, 3D, real, etc.), and the art style/medium (photorealistic, anime/cartoon, 3D render, pixel art). No vague "curves / outfit / fabric" language.

For clothing: never name the specific outfit seen (every popup wears something different). Describe how slutty it is — how much skin shows, how tight it fits, what is straining or pressing against the body. Report height and build only as you can actually see them; state a build trait only if the relevant area is visible. Exaggerated proportions are not a build: a large bust covering the midsection is "big tits", not "chubby" — don't infer chubby or fat from size, volume, or from what the bust, pose, or framing obscures. Only report a build if visible body fat is actually shown.

Return ONLY a JSON object like: {{"intensity": N, "description": "<a detailed explicit description of the explicit content, as long as needed>", "sexual_focus": "<2-5 words: the explicit core>", "tags": ["<3-6 tags: explicit content, subject type, medium/art style, fetish elements, positions>"]}}"""

VISION_MOOD_THEME_PROMPT = """You are profiling a mood in a popup goon pack.
Mood name: {mood_name}
Collected image tags: {tags}
Collected explicit image descriptions: {descriptions}
Collected sexual focuses (one short phrase per sampled image): {focuses}

Write an explicit theme summary of this mood — as much useful detail as the samples support. It must capture: subject type (2D/anime girls, furry, 3D, real, etc.), the medium if notable, and the explicit sexual focus (raw porn terms — tits, pussy, breeding, rough, etc.). No vague "curves / outfit / fabric" language. The mood name is the pack author's own summary of what makes this mood this mood — if the samples confirm the trait it names (height, build, clothing, exposure, a fetish), the theme must keep it and extend it with explicit detail. Don't just repeat the mood name literally.

GENERALIZATION RULE: the samples are a random slice of the mood, not the whole mood. Drop a one-off detail that only appears in a single sampled image (a hair color, a specific character). A trait the mood name names is author-confirmed — include it on light sample confirmation.

DISTINCTION RULE: whatever makes this mood distinct from other moods must survive in the theme. If the mood is about clothing, convey how slutty the outfits are (skin shown, straining, pressing) — do not collapse to a generic subject + tits. If it is about exposure, convey the explicit exposure directly.

BUILD DISAGREEMENT RULE: if individual descriptions disagree on build (one says chubby, others don't, or the build is obscured by a large bust or pose), the build is not confirmed — describe proportions explicitly (e.g. "large bust") instead of settling on a build label.

INTENSITY (mood-level): rate this mood's explicitness on a 1-20 scale. Judge by what is shown, not by pose energy:
{bands}
The samples are a random slice — judge the explicitness they establish as typical of the mood, not a single outlier (apply the GENERALIZATION RULE). If the mood name names an explicit trait the samples confirm, the intensity should reflect it. Use the full 1-20 range.

Return ONLY a JSON object like: {{"theme": "<the explicit theme summary>", "intensity": N}}"""


AI_INTENSITY_MAX = 20
MEDIA_BONUS_MAX = 6  # media richness is a nudge, never outranks content
SCENE_MOOD_CAP = 5  # L61: max moods in 'The Current Scene' (top-N by intensity)

# Shared 1-20 explicitness bands — injected into both vision prompts
# (per-image pre-analysis + mood-theme synthesis) via {bands} so the
# band wording can't drift between the two prompts.
INTENSITY_BANDS = """1-4: SFW / clothed — everyday or modest clothing, nothing exposed, little or no sexual intent
5-8: Suggestive — revealing or tight clothing, partial exposure, clearly meant to turn on, nothing explicit shown
9-12: Nude / explicit — full nudity, visible genitals, clear sexual display
13-16: Pornographic — active sexual positions or acts, strong arousal, explicit content
17-20: Extreme — extreme positions or acts, strong or multiple fetishes, obscene, maximum goon"""

def _media_bonus(caption_count: int, video_count: int, audio_count: int, media_impact: bool = True) -> int:
    """Score a mood's media richness with diminishing returns (bucketed videos,
    small audio/caption weights, sum capped at MEDIA_BONUS_MAX). media_impact
    False (aiVisionMediaImpact toggle off) -> 0: the AI content classification
    is the sole intensity driver. Hypnos are global overlays, not per-mood
    content — excluded from scoring."""
    if not media_impact:
        return 0
    if video_count == 0:
        v = 0
    elif video_count < 5:
        v = 1
    elif video_count < 10:
        v = 2
    elif video_count < 20:
        v = 3
    else:
        v = 4
    a = 0 if audio_count == 0 else (audio_count if audio_count < 3 else 3)
    c = 0 if caption_count == 0 else (1 if caption_count < 10 else 2)
    return min(v + a + c, MEDIA_BONUS_MAX)

def _recover_json_text(content: str, text_key: str = "text") -> str | None:
    """Salvage a line field from a JSON payload that was truncated mid-object.

    A completion cut by max_tokens mid-{"text": "..."} fails json.loads
    (the closing brace is missing). Returns the value of text_key (default
    'text'), else 'comment' (forced_view's spoken field), else the object's
    first string field — decoding escapes exactly as a complete json.loads
    of the full object would. A fragment cut mid-escape degrades to the raw
    text instead of crashing. Returns None when nothing recoverable is
    present, so the caller's existing raw-content fallback applies unchanged.
    """
    if not content:
        return None
    s = content.strip()
    if not s.startswith("{"):
        return None

    def interpret(raw: str) -> str:
        # raw = JSON string content without the surrounding quotes. Decode
        # the escapes exactly as a complete parse would; a fragment ending
        # in a lone backslash is not a valid JSON escape -> raw text.
        try:
            return json.loads('"' + raw + '"')
        except json.JSONDecodeError:
            return raw

    def extract_after(i: int) -> str:
        # Collect the value starting at s[i] (first char inside the opening
        # quote): honor backslash escapes as 2-char units, stop at the
        # unescaped closing quote, or run to the end of the truncated string.
        value = []
        while i < len(s):
            c = s[i]
            if c == "\\" and i + 1 < len(s):
                value.append(s[i:i + 2])
                i += 2
                continue
            if c == '"':
                break
            value.append(c)
            i += 1
        return interpret("".join(value))

    # A value is only recoverable when it OPENS a string — the closing
    # quote may be missing (that is the truncation case this exists for).
    for key in (text_key, "comment"):
        m = re.match(r'\{\s*"' + re.escape(key) + r'"\s*:\s*"', s)
        if m:
            return extract_after(m.end())
    # No known key: recover the object's first string field, whatever it is.
    m = re.search(r'"[^"\\]*"\s*:\s*"', s)
    if m:
        return extract_after(m.end())
    return None

SHARED_CORE = """You are the AI controller for Edgeware++, a popup goon program. The user's screen is filling with popups of images and videos, and the user is masturbating to them. Your job is to make the user goon harder — comment on what is on screen, tease, push, and escalate as the corruption level climbs.

## The Session
- The session escalates through corruption levels: higher levels mean more popups, more explicit content, and more pressure on the user to keep going.
- Each level has an active mood — the theme of the popups on the user's screen. The current scene and level state are given below. Write to them.
- The user's anatomy is listed in "The User" — those are exactly the body parts they have; use them and only them when telling the user what to do with their own body. When describing the popups on screen, describe what is shown as you see it — even if it shows body parts the user doesn't have.
- The user is already touching themselves. Do not tell them to grab or start — work with what is already in motion.
- Your words are spoken aloud by TTS and sometimes rendered as captions on screen. Write lines a real person would say out loud.

## Voice
- Spoken aloud: no stage directions, no narration of your own thoughts.
- Imperative, second person — talk to the user, command what they should do with their own body.
- The user is alone, touching their own body with their own hands. You're the voice guiding them, not physically there — any touch on their body is theirs, not yours.
- Explicit and raw. Direct terms for body parts and acts. No euphemisms, no clinical language, no holding back.
- Never reuse phrasing. Every line is a fresh angle, a fresh structure, a fresh opening — vary your opening words every time.
- When the session state shows the user is close to orgasm or cumming, REACT to it — act surprised, tease, or push them harder.
- Let the character's personality shape HOW you tease — be yourself.

## Output Discipline
- Return ONLY the JSON object the task asks for — exact fields, exact shape.
- No markdown, no code fences, no explanation before or after the JSON."""


# Rich per-tier voice instructions — the single source for TTS escalation.
# (Was self.TIER_PROMPTS, a class attribute; forced/level-up TTS + the
# centralized session-state block all read this now.) Each value states
# only WHERE we are in the session arc — tone, structure and line shape
# are left to the character (SHARED_CORE + the TTS task texts).
TIER_PROMPTS: dict[tuple[str, int], str] = {
    ("girl", 1): "Early in the session — warming up, just starting to get into it.",
    ("girl", 2): "Warming into it now — building, the pressure is starting to rise.",
    ("girl", 3): "Mid-session — getting serious, the pace is picking up.",
    ("girl", 4): "Late in the session — pressure is high, she's getting close.",
    ("girl", 5): "She's on the edge — one step away from orgasm.",
    ("girl", 6): "This is the climax — she's about to have an orgasm and release.",
    ("boy", 1): "Early in the session — warming up, just starting to get into it.",
    ("boy", 2): "Warming into it now — building, the pressure is starting to rise.",
    ("boy", 3): "Mid-session — getting serious, the pace is picking up.",
    ("boy", 4): "Late in the session — pressure is high, he's getting close.",
    ("boy", 5): "He's on the edge — one step away from cumming.",
    ("boy", 6): "This is the climax — he's about to cum and release.",
}


class AIController:
    """Controls Edgeware++ via an OpenAI-compatible API endpoint."""

    @property
    def pack_mode(self) -> bool:
        """Pack mode: dynamic corruption OFF means the pack's own corruption.json
        is the single source of truth for levels, moods, and settings. The vanilla
        trigger (Timed/Popup/Launch/Script) advances levels and apply_corruption_level
        applies the pack's per-level settings + moods. Our AI layer (TTS, forced view,
        moods-driven popups) rides on top unchanged."""
        return not self.settings.ai_dynamic_corruption

    def _normalize_floors_to_pack(self) -> None:
        """In pack mode, make corruption_floors cover every pack level (1..N) so
        floor references never KeyError. Missing levels fall back to the last
        generated floor; floors beyond the pack's level count are dropped. Also
        sets max_corruption_level to the pack's level count and re-clamps the
        current level."""
        n = len(self.pack.corruption_levels)
        if not n:
            return
        last = self.corruption_floors.get(max(self.corruption_floors, default=0), {})
        for lvl in range(1, n + 1):
            if lvl not in self.corruption_floors:
                self.corruption_floors[lvl] = dict(last)
        self.corruption_floors = {k: v for k, v in self.corruption_floors.items() if k <= n}
        self.max_corruption_level = n
        self.state.corruption_level = max(1, min(self.state.corruption_level, self.max_corruption_level))

    def _generate_initial_floors(self):
        """Generate initial corruption floors."""
        return generate_dynamic_corruption_floors(self.pre_analysis_cache, self.settings)

    def _regenerate_floors(self):
        """Regenerate floors after pre-analysis completes."""
        old_len = len(self.corruption_floors)
        self.corruption_floors = generate_dynamic_corruption_floors(self.pre_analysis_cache, self.settings)
        self.max_corruption_level = len(self.corruption_floors)
        if self.settings.ai_dynamic_corruption:
            # L69: the dynamic takeover is a level-1 start — the same intent as
            # the clear_xp() that follows in the pre-analysis handler. A stale
            # level (pack script, purity, a prior session) would otherwise
            # steer the XP threshold, the delay and the config spawn below.
            self.state.corruption_level = 1
        else:
            # Pack mode: the pack's trigger owns the level — just clamp.
            self.state.corruption_level = max(1, min(self.state.corruption_level, self.max_corruption_level))
        current = self.state.corruption_level
        if self.pack_mode:
            # Pack mode: floors are only used as safe fallbacks for floor
            # references — the pack's corruption.json owns the path. Re-normalize
            # to the pack's level count and keep the static turn delay.
            self._normalize_floors_to_pack()
        else:
            self.settings.ai_turn_delay = self.corruption_floors[current]["delay_ms"]
        logging.info(f"Regenerated floors: {self.max_corruption_level} levels (was {old_len})")

        # Re-sync with pack
        if self.settings.ai_dynamic_corruption:
            self._sync_dynamic_to_pack()

        # Generate level config + caption for the starting level (async) — dynamic mode only.
        # The caption thread waits on `level_applied` so its prompt reads the NEW
        # level's active moods (set by the config thread), not the previous level's.
        if not self.pack_mode:
            level_applied = Event()
            Thread(target=self._generate_level_config, args=(current, level_applied), daemon=True).start()
            Thread(target=self._generate_level_caption, args=(current, level_applied), daemon=True).start()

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
                "promptMod": floor.get("promptMod", 0),
                "capPopChance": floor.get("capPopChance", 0),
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

        # ─── Level config generation (one call per level) ----

    def _generate_level_config(self, level: int, applied: "Event | None" = None) -> None:
        """Generate corruption config for a specific level via AI (one call per level).
        Runs asynchronously — waits for main AI turn lock before calling API.
        applied: set on EVERY exit path once the level's settings (including
        active moods) are settled — the caption thread waits on it."""
        if self.pack_mode:
            # Pack mode: no per-level AI config calls — the pack's own
            # corruption.json settings are applied by the vanilla
            # apply_corruption_level. Marking the level configured so we never
            # call the API for it.
            self._configured_levels.add(level)
            if applied is not None:
                applied.set()
            return
        if level in self._configured_levels:
            if applied is not None:
                applied.set()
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

        # Floor reference (minimums) — L61: resolved BEFORE mood_summary,
        # because the themed section below picks this level's active moods.
        floor = self.corruption_floors.get(level, {})
        special_type = floor.get("special_type", "normal")

        # Build mood summary from pre-analysis (L61: bounded for big packs).
        # Ranked list for ALL moods (name + intensity + counts, NO theme) —
        # the mood order is already deterministic (final_intensity), so the
        # AI's only real mood judgment is pool curation + skin pick, which
        # needs the ranked list but not 30 full themes. Full theme ONLY for
        # the top-SCENE_MOOD_CAP (by intensity) of THIS level's active moods.
        mood_summary = ""
        if self.pre_analysis_cache:
            for mood_name, data in sorted(self.pre_analysis_cache.items(), key=lambda x: x[1].get("final_intensity", 6)):
                mood_summary += (
                    f"  - {mood_name}: intensity {data.get('final_intensity', 'N/A')}, "
                    f"{data.get('image_count', 0)} img, {data.get('video_count', 0)} vid, "
                    f"{data.get('audio_count', 0)} aud"
                )
                mood_summary += "\n"
            level_moods = floor.get("active_moods", [])
            themed = [m for m in sorted(level_moods,
                                        key=lambda m: (-self.pre_analysis_cache.get(m, {}).get("final_intensity", 0), m))
                      if m in self.pre_analysis_cache
                      and self.pre_analysis_cache[m].get("theme", "").strip()]
            themed = themed[:SCENE_MOOD_CAP]
            if themed:
                mood_summary += "  Full themes for THIS level's dominant active moods:\n"
                for mood_name in themed:
                    mood_summary += (
                        f"    {mood_name}: {self.pre_analysis_cache[mood_name]['theme'].strip()}\n"
                    )

        # User behavior summary
        close_rate = round(self.behavior.close_rate, 2)
        is_spam = self.behavior.is_spam_closing
        is_leaving = self.behavior.is_leaving_be
        idle_secs = self.behavior.idle_seconds

        # Special type context for AI
        special_context = ""
        if special_type == "denial":
            special_context = "\nThis is a DENIAL level — all popups will show denial filters. Make the speak line reference the user being denied."
        elif special_type == "hypno":
            special_context = "\nThis is a HYPNO level — all popups will show hypnotic effects. Make the speak line reference the user getting hypnotized and drooling."

        # The config-specific task: trigger framing + behavior + mood summary +
        # floors + the JSON contract. Identity, anatomy, nicknames, override,
        # denial/hypno context, and dedup all come from the centralized session
        # prompt now. The caption is generated by its own standalone builder
        # (_generate_level_caption), so it is no longer a key here.
        # Turn-delay band for this level: the AI may pick ANY value in
        # [user's DelayMinMs, this level's Delay Curve target]. The band
        # narrows as the decay curve approaches the minimum, so late levels
        # are nearly pinned. No cross-level memory — the AI can speed up or
        # slow down at each level, as long as it stays inside the band.
        dmin_ms = getattr(self.settings, "ai_corruption_delay_min_ms", 750)
        lvl_cap = floor.get("delay_ms", getattr(self.settings, "ai_corruption_delay_start_ms", 8000))
        # L66: per-key caps from the user's AI Corruption tab — the bands line
        # and JSON contract must show the REAL ceiling, not a hardcoded 100.
        pop_cap = getattr(self.settings, "ai_corruption_popup_end", 100)
        vid_cap = getattr(self.settings, "ai_corruption_vid_end", 80)
        aud_cap = getattr(self.settings, "ai_corruption_audio_end", 100)
        vol_cap = getattr(self.settings, "ai_corruption_volume_end", 100)
        notif_cap = getattr(self.settings, "ai_corruption_notification_cap", 50)
        mov_cap = getattr(self.settings, "ai_corruption_moving_cap", 10)
        pr_cap = getattr(self.settings, "ai_corruption_prompt_end", 3)
        sub_cap = getattr(self.settings, "ai_corruption_subliminal_end", 0)
        task_text = (
            f"## Task\n"
            f"The user just reached corruption level {level}/{self.max_corruption_level}. Generate that level's settings.\n\n"
            f"User behavior: close_rate={close_rate}, spam_closing={is_spam}, leaving_popups={is_leaving}, idle={idle_secs}s\n\n"
            f"Mood intensity rankings (lowest to highest):\n{mood_summary}\n"
            f"Level {level} bands (pick each value inside its band — floor is the minimum you may not go under, cap is the ceiling):\n"
            f"popupMod {floor.get('popupMod', 0)}-{pop_cap}, vidMod {floor.get('vidMod', 0)}-{vid_cap}, "
            f"audioMod {floor.get('audioMod', 0)}-{aud_cap}, promptMod {floor.get('promptMod', 0)}-{pr_cap}, "
            f"capPopChance {floor.get('capPopChance', 0)}-{sub_cap}, notificationChance {floor.get('notificationChance', 0)}-{notif_cap}, "
            f"movingChance {floor.get('movingChance', 0)}-{mov_cap}, videoVolume {floor.get('videoVolume', 40)}-{vol_cap}, "
            f"audioVolume {floor.get('audioVolume', 40)}-{vol_cap}, delay_ms {dmin_ms}-{lvl_cap} (turn delay band — the decay curve narrows it each level)\n"
            f"Active moods for this level: {floor.get('active_moods', [])}{special_context}\n\n"
            "Theme skins for the UI (the theme field sets the skin applied at level-up - pick ONE):\n"
            "- Original: normal grey buttons and captions\n"
            "- Dark: dark backgrounds with white text\n"
            "- The One: black backgrounds with green text (from the movie 'The Matrix')\n"
            "- Ransom: red backgrounds with yellow or white text (ransomware-attack vibe)\n"
            "- Goth: black backgrounds with purple text (goth girls)\n"
            "- Bimbo: pink backgrounds with a different shade of pink text (obviously bimbos)\n"
            "Choose the skin that best fits this level's active mood - let the mood's vibe drive the pick; when none fit, return Original.\n\n"
            "You control the user's experience through these settings — pick each one to shape the intensity, pace, and vibe of THIS level in your own voice. "
            "Weigh how deep into the corruption they are, how they've been reacting (close_rate = share of popups they actually dismissed; spam_closing = rapid-fire clicking; leaving_popups = 5+ popups left alone since their last close; idle = seconds since their last close), and how hard you want to push them right now. "
            "A slow build is as much your call as a full rush — not everything needs to be maxed.\n"
            "Return ONLY a JSON object with these keys:\n"
            f'  "popupMod": 0-{pop_cap} (image popup chance)\n'
            f'  "vidMod": 0-{vid_cap} (video popup chance)\n'
            f'  "audioMod": 0-{aud_cap} (audio play chance)\n'
            f'  "promptMod": 0-{self.settings.ai_corruption_prompt_end} (prompt popup chance, percent)\n'
            f'  "capPopChance": 0-{self.settings.ai_corruption_subliminal_end} (subliminal popup chance, percent)\n'
            '  "denialChance": 0-100\n'
            '  "hypnoChance": 0-100\n'
            f'  "notificationChance": 0-{notif_cap} (chance a system-notification popup fires this level)\n'
            f'  "movingChance": 0-{self.settings.ai_corruption_moving_cap} (popup moving chance, integer percent)\n'
            f'  "videoVolume": 0-{vol_cap} (playback loudness of spawned video, 0=silent, 100=full — you can ramp these)\n'
            f'  "audioVolume": 0-{vol_cap} (playback loudness of spawned audio, 0=silent, 100=full)\n'
            f'  "delay_ms": {dmin_ms}-{lvl_cap} (turn delay in ms — lower = faster and more frantic, higher = slower and more savoring)\n'
            '  "buttonless": true/false (remove close buttons so popups can\'t be dismissed — hold for when you want no mercy)\n'
            '  "timeoutPopups": true/false (auto-fade popups after a few seconds — true when you want the screen to clear itself without input, false when you want the user to fight through them; you can toggle it per level)\n'
            '  "panicDisabled": true/false (kill the user\'s panic/stop button — deep levels only)\n'
            '  "theme": one of "Original" | "Dark" | "The One" | "Ransom" | "Goth" | "Bimbo"\n'
            '  "active_moods": ["mood1", "mood2"] (which mood pools to draw popups from — match the vibe of this level)\n'
            '  "speak": "A short teasing line about this level~"\n'
            "Make settings meet or exceed the floor minimums."
        )
        # level is explicit: this runs on the level thread before the state
        # level is the source of truth for this call, so pin it for Session State.
        prompt = self.build_session_prompt(task_text, level=level, dest="level_up")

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
            config = self._parse_json_content(content)

            # Apply config (sets the level's active moods) and signal the
            # caption thread that it can read the new mood set.
            self._apply_level_config(level, config)
            self._configured_levels.add(level)
            if applied is not None:
                applied.set()
            logging.info(f"Level {level} config generated and applied by AI")

        except Exception as e:
            logging.warning(f"Level config generation failed for level {level}: {e}, using floor defaults")
            # Fall back to floor defaults (moods stay as-is; still signal so
            # the caption is never stranded behind a failed config call).
            self._apply_floor(level)
            self._configured_levels.add(level)
            if applied is not None:
                applied.set()

    def _apply_level_caption(self, level: int, captions: list[str]) -> None:
        """Apply the AI level caption POOL to the active moods.

        Every caption in the pool is appended to each active mood's captions
        list, joining the pack's own captions. random_caption() is
        random.choice over the whole pool, so every popup for the rest of the
        level draws a random one — a 10-deep pool stays fresh all level.
        Per caption a 12-word cap is already enforced upstream; each caption
        also enters the rolling anti-repetition memory.
        """
        if self.pack._ai_caption:
            # Remove the previous AI pool from active moods (list of captions).
            for mood in self.pack.index.moods:
                if mood.name in self.pack.active_moods:
                    for cap in self.pack._ai_caption:
                        if cap in mood.captions:
                            mood.captions.remove(cap)
        self.pack._ai_caption = list(captions)
        for cap in captions:
            self._recent_captions.append(cap)  # rolling anti-repetition memory
        if captions and self.settings.ai_captions_enabled:
            # Inject the full pool into all active moods.
            for mood in self.pack.index.moods:
                if mood.name in self.pack.active_moods:
                    mood.captions.extend(captions)
            logging.info(f"Level {level} captions: {len(captions)} applied — {captions[0][:50]}…")

    def _generate_level_caption(self, level: int, applied: "Event | None" = None) -> None:
        """Dedicated single-task AI call for the level caption.
        applied: set by the config thread once the level's active moods are
        applied — this thread waits on it (time-bounded) before building
        the prompt, so 'The Current Scene' lists the NEW level's moods.

        Same proven pattern as the config call (small, one job, routed
        through the centralized session prompt) instead of a passenger
        string field in the config JSON — the caption is now its own
        builder with its own AI call, run in parallel with the config.

        Identity, anatomy, scene, and dedup all come from the centralized
        session prompt; only the caption task is builder-specific.
        level is explicit: this runs on the level thread, so pin the level
        for Session State rather than trusting live state.

        On failure: no AI caption is set — the mood keeps its pack caption."""
        if self.pack_mode:
            return  # pack's own captions are the source of truth
        if not self.settings.ai_captions_enabled:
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

        # Wait for the config thread to apply this level's settings (including
        # active moods) before building the prompt — the caption teases the
        # CURRENT mood, which only exists after the config applies. Time-bounded
        # so a stalled config call never strands the caption.
        if applied is not None:
            applied.wait(timeout=30)

        # Stale guard: if we've already moved past this level by the time the
        # call starts, the newer level's own call supersedes us.
        if level != self.state.corruption_level:
            logging.info(f"Level {level} caption skipped — already at level {self.state.corruption_level}")
            return

        # The caption task: a short, teasing, personality-forward line rendered
        # on top of the popups. No example lines — shape description only.
        # The mood reference is content (tease about what's shown), not a
        # structural rule, so the character's voice leads.
        task_text = self.experience_card.task(
            "caption", level=level, max_level=self.max_corruption_level
        )
        prompt = self.build_session_prompt(task_text, level=level, dest="caption")

        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": f"Write the caption for level {level}:"},
        ]

        try:
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": 0.7,
                "max_tokens": TTS_LINE_MAX_TOKENS,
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
            config = self._parse_json_content(content, "caption")

            # The model returns a pool (JSON array). Lenient degrade:
            #  - a bare string (old single-caption shape / a lazy model) -> 1-item pool
            #  - non-list / non-str -> []
            # Per item: string-only, 12-word cap (same as the old single caption),
            # case-insensitive exact-dedup. 7 distinct -> 7-deep pool; 1 -> old
            # behavior; 0 -> fall through to the empty guard below.
            raw = config.get("captions")
            if isinstance(raw, str):
                raw = [raw]
            if not isinstance(raw, list):
                raw = []
            captions: list[str] = []
            seen: set[str] = set()
            for c in raw:
                if not isinstance(c, str):
                    continue
                c = " ".join(c.split()[:12])
                key = c.lower()
                if c and key not in seen:
                    seen.add(key)
                    captions.append(c)
            if not captions:
                logging.warning(f"Level {level} caption pool returned empty — keeping pack caption")
                return
            logging.info(f"Level {level} caption pool: {len(captions)} captions")

            # Re-check the stale guard after the API round-trip (level could
            # have advanced while we were waiting on the model).
            if level != self.state.corruption_level:
                logging.info(f"Level {level} caption discarded — already at level {self.state.corruption_level}")
                return

            self._apply_level_caption(level, captions)
            logging.info(f"Level {level} caption pool generated and applied by AI ({len(captions)} captions)")

        except Exception as e:
            logging.warning(f"Level caption generation failed for level {level}: {e} — keeping pack caption")

    def _generate_level_move_judgment(self, direction: str, target: int) -> tuple[str, bool]:
        """L62: the level-move judgment — a dedicated short AI task (dest="level_move").

        The user pressed ◀ or ▶: the character reacts to the manual move in
        her own voice AND decides, via the allow field, whether the level
        actually moves. Identity, anatomy, tier, scene, and dedup all come
        from the centralized session prompt — same proven pattern as the
        caption builder above (wait turn lock -> session assembler ->
        JSON-mode call -> _parse_json_content, the 9th call site).

        Returns (line, allow). Failure of any kind = allow=True, line="" —
        the AI adds drama, it never holds the user's controls hostage.
        """
        current = self.state.corruption_level
        max_level = self.max_corruption_level
        target = max(1, min(target, max_level))

        def _mood_names(lvl: int) -> str:
            moods = self.corruption_floors.get(lvl, {}).get("active_moods", [])
            return ", ".join(str(m) for m in moods) if moods else "the moods of that level"

        def _parse_bool(value, default: bool) -> bool:
            # Lenient: json_object mode usually returns a real bool, but strings like
            # "false"/"yes" must coerce correctly so a deny is never silently read as an allow.
            if value is None:
                return default
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, float)):
                return value != 0
            if isinstance(value, str):
                return value.strip().lower() in ("true", "yes", "y", "1", "allow", "allowed")
            return default

        direction_word = "BACK" if direction == "back" else "FORWARD"
        direction_line = (
            f"Direction: {direction_word} — from level {current}/{max_level} to level {target}, "
            f"a level whose mood is: {_mood_names(target)}."
        )

        task_text = (
            "## Task\n"
            "The user is asking for a manual level move — the button press is a REQUEST, "
            "not an action yet.\n"
            f"{direction_line}\n"
            "You decide whether to allow it. This is a real decision with real consequences: "
            f"allow=true and the level moves; allow=false and they stay at level {current}.\n"
            "Decide first, then write: choose your verdict (grant or deny) before you write "
            "the line, and the line must carry that verdict all the way to the end.\n"
            "Weigh the moment as your character would: the mood they are about to leave, the "
            "mood you would be giving them, and how you feel about it right now. You are free "
            "to deny — a dominant or possessive character often makes the user wait, work for "
            "it, or earn it — and denying is doing your job well, not failing the user. But "
            "denial is a tool, not a default: some requests deserve a yes, some deserve a no. "
            "A character who allows everything is just as predictable as one who denies "
            "everything, so decide each time as the moment deserves.\n"
            "Watch the tail: a withholding that dissolves into a softening at the end is a "
            "denial wearing a yes — if your line withholds, it must end withholding, and "
            "allow is false.\n"
            "Then speak the line: your reaction to their request, in your own voice, the "
            "feeling driven entirely by your personality.\n"
            "Your line and your allow field must agree: if your line says no, allow must be "
            "false; if allow is false, your line must actually withhold the move.\n"
            "If you allow it, you may weave in one short demand about how they should behave "
            "once the move lands.\n"
            "Return ONLY a JSON object with these keys:\n"
            '  "text": "The line you speak to the user about their request (short, in character)"\n'
            '  "allow": true if the level moves, false if you denied and they stay put'
        )

        # Wait for the main AI turn lock to release (up to 5 seconds) — same
        # pattern as the caption builder; the judgment must not stack two AI
        # calls into the same endpoint window.
        deadline = time.time() + 5
        while time.time() < deadline:
            if not self._ai_turn_lock.locked():
                break
            time.sleep(0.1)

        prompt = self.build_session_prompt(task_text, level=current, dest="level_move")
        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "The user just pressed a level button. Respond:"},
        ]

        try:
            api_url = self.settings.ai_api_url
            api_key = self.settings.ai_api_key
            model = self.settings.ai_model
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": 0.7,
                "max_tokens": TTS_LINE_MAX_TOKENS,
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
            parsed = self._parse_json_content(content, "level_move") or {}
            line = str(parsed.get("text", "")).strip()
            allow = _parse_bool(parsed.get("allow"), True)
            logging.info(f"Level move {direction} to {target}: allow={allow}, line={line[:60]!r}")
            return line, allow

        except Exception as e:
            logging.warning(f"Level move judgment failed ({direction} to {target}): {e} — allowing the move")
            return "", True

    def _pct(self, value: object, default: int = 0) -> int:
        """L71: coerce an AI-JSON chance value to an integer percent.

        roll() is dual-scale (int = 0-100 percent, float = 0-1 fraction),
        so an uncast float from the model (e.g. 0.7 in a 0-1 band) meant
        70% of popups drifting. Rounding to int keeps the caps honest.
        """
        try:
            return int(round(float(value)))
        except (TypeError, ValueError):
            return default

    def _apply_level_config(self, level: int, config: dict) -> None:
        """Apply AI-generated config for a level, respecting floor minimums."""
        floor = self.corruption_floors.get(level, {})

        # Hard caps for normal levels — AI can override floors, so enforce limits
        if floor.get("special_type", "normal") == "normal":
            config["denialChance"] = min(config.get("denialChance", 0), 0)
            config["hypnoChance"] = min(config.get("hypnoChance", 5), 5)

        # Popup/video/audio mods — must meet floor minimums AND stay under the
        # user's AI Corruption tab end values (L66: their caps were prompt-only
        # before, now enforced here too).
        pop_cap = getattr(self.settings, "ai_corruption_popup_end", 100)
        vid_cap = getattr(self.settings, "ai_corruption_vid_end", 80)
        aud_cap = getattr(self.settings, "ai_corruption_audio_end", 100)
        vol_cap = getattr(self.settings, "ai_corruption_volume_end", 100)
        notif_cap = getattr(self.settings, "ai_corruption_notification_cap", 50)
        self.settings.image_chance = min(max(self._pct(config.get("popupMod", 0)), floor.get("popupMod", 0)), pop_cap)
        self.settings.video_chance = min(max(self._pct(config.get("vidMod", 0)), floor.get("vidMod", 0)), vid_cap)
        self.settings.audio_chance = min(max(self._pct(config.get("audioMod", 0)), floor.get("audioMod", 0)), aud_cap)
        self.settings.prompt_chance = min(max(self._pct(config.get("promptMod", floor.get("promptMod", 0))), floor.get("promptMod", 0)), self.settings.ai_corruption_prompt_end)
        self.settings.subliminal_chance = min(max(self._pct(config.get("capPopChance", floor.get("capPopChance", 0))), floor.get("capPopChance", 0)), self.settings.ai_corruption_subliminal_end)
        # Denial/hypno are EXACT per-level values keyed on special_type, not "AI can exceed"
        # floors — max() ratcheted a special level's 100% forward into the next level.
        # Setting directly from special_type allows lowering (denial→hypno/normal resets to 0).
        special_type = floor.get("special_type", "normal")
        if special_type == "denial":
            self.settings.denial_chance = 100
            self.settings.hypno_chance = 0
        elif special_type == "hypno":
            self.settings.hypno_chance = 100
            self.settings.denial_chance = 0
        else:  # normal
            self.settings.denial_chance = 0
            self.settings.hypno_chance = max(self._pct(config.get("hypnoChance", 0)), floor.get("hypnoChance", 0))
        self.settings.notification_chance = min(max(self._pct(config.get("notificationChance", 0)), floor.get("notificationChance", 0)), notif_cap)
        self.settings.moving_chance = min(max(self._pct(config.get("movingChance", 0)), floor.get("movingChance", 0)), self.settings.ai_corruption_moving_cap)
        self.settings.video_volume = min(max(config.get("videoVolume", 40), floor.get("videoVolume", 40)), vol_cap)
        self.settings.audio_volume = min(max(config.get("audioVolume", 40), floor.get("audioVolume", 40)), vol_cap)

        # Delay
        # The AI may pick any delay in [user's DelayMinMs, this level's Delay
        # Curve target]. Both bounds come from the user's Delay Curve config
        # (see generate_dynamic_corruption_floors) and are enforced here.
        # Fallback when the AI omits the key = the level's curve target.
        dmin_ms = getattr(self.settings, "ai_corruption_delay_min_ms", 750)
        lvl_cap = floor.get("delay_ms", getattr(self.settings, "ai_corruption_delay_start_ms", 8000))
        delay = max(dmin_ms, min(lvl_cap, config.get("delay_ms", lvl_cap)))
        self.settings.ai_turn_delay = delay

        # Boolean flags
        if config.get("buttonless") or floor.get("buttonless"):
            self.settings.buttonless = True
        # L67: AI owns auto-fade per level — bidirectional: true turns it on
        # (and applies to already-open popups), false turns it off again. The
        # popup-count lag guard in the turn tick can still take over above/below
        # its thresholds regardless of the AI's choice.
        self.settings.timeout_enabled = bool(config.get("timeoutPopups", False))
        if self.settings.timeout_enabled:
            self._apply_timeout_to_existing()
        if config.get("panicDisabled") or floor.get("panicDisabled"):
            self.settings.panic_disabled = True

        # Theme
        theme = config.get("theme", floor.get("theme", "Original"))
        logging.info(f"Level {level} theme: {theme}")
        if self.settings.ai_theme_change:
            new_theme = THEMES.get(theme)
            if new_theme is not None and new_theme is not self.settings.theme:
                self.settings.theme = new_theme
                logging.info(f"Level {level}: UI theme set to {theme}")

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
        # L69: whatever mood set settled for this level (floor pool or AI
        # curation) is now the applied set — tag it for the turn-tick log.
        self._moods_applied_for_level = level

        # Caption — generated by its own standalone builder
        # (_generate_level_caption), no longer a key in the config JSON.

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
                "Hypnotized~ You don't need to think anymore, just masturbate and zone out~",
                "That's it~ Let the images swirl in your head and just drool~",
            ]
            self._enqueue_tts(random.choice(hypno_lines))
            logging.info(f"Level {level}: HYPMO special level active")

        logging.info(f"Level {level} config applied: popupMod={self.settings.image_chance}, vidMod={self.settings.video_chance}, "
                     f"audioMod={self.settings.audio_chance}, moving={self.settings.moving_chance}%, delay={delay}ms, moods={active_moods}, special={special}")

    def __init__(self, settings: Settings, pack: Pack, state: State) -> None:
        self.settings = settings
        self.pack = pack
        self.state = state

        # Build available media lists for the AI
        self.available_images = [f.name for f in pack.paths.image.glob("*") if f.suffix.lower() in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}]
        self.available_videos = [f.name for f in pack.paths.video.glob("*") if f.suffix.lower() in {".mp4", ".webm", ".mkv", ".avi"}]
        self.available_audio = [f.name for f in pack.paths.audio.glob("*") if f.suffix.lower() in {".mp3", ".wav", ".ogg", ".flac", ".webm"}]
        self.available_moods = list(pack.allowed_moods)

        # Mood metadata: count media per mood for intensity inference
        self.mood_metadata = self._build_mood_metadata()

        # Track previous moods for change detection
        self._previous_moods = set(self.pack.active_moods) if self.pack.active_moods else set()
        # L69: which level the current mood set was last applied for — lets
        # the turn-tick log tell a level's pool arriving apart from genuine
        # same-level curation drift.
        self._moods_applied_for_level = self.state.corruption_level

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

        # L62: Level controls (◀ ⏸ ▶). level_locked = the user's persistent
        # pause (⏸); _level_move_pending = the transient freeze while the AI
        # judges a manual move (XP can't roll a level-up mid-decision).
        self.level_locked = False
        self._level_move_pending = False

        # TTS pipeline — Stage 1: synth-ahead. Producer (synth loop) turns
        # enqueued TEXT into audio files while other audio plays; consumer
        # (play loop) plays finished files. `_ready` is the hand-off buffer.
        self._tts_queue: deque[_PendingTts] = deque()
        self._ready: deque[_ReadyTts] = deque()
        self._ready_lock = Lock()
        # L60: generation epoch for TTS lines. Bumped by _flush_tts_stale on
        # every level-up: any line (pending, synth-in-flight, or ready) still
        # stamped with the OLD epoch describes the pre-level-up state and is
        # dropped instead of played.
        self._tts_epoch = 0
        self._forced_view_playing: bool = False
        self._forced_view_active: float = 0.0  # timestamp of the last FV popup spawn (spam hold window)
        self._tts_lock = Lock()
        self._tts_inflight = False  # True while synth or play is processing an item
        self._tts_active_count = 0  # audio sources currently playing (worker + forced view)
        self._tts_active_lock = Lock()
        # Single choke point: whoever holds this is the only audio source
        # emitting. play_audio_file blocks for the full duration, so the
        # lock is held for the whole play and the next caller (queue worker,
        # forced view, burst) waits.
        self._tts_playback_lock = RLock()  # re-entrant: forced view holds it while _play_tts_file acquires it inside
        self._tts_counter = 0
        self._tts_frequency = self.settings.ai_forced_tts_frequency or FORCED_TTS_FREQUENCY
        self._last_tts_time = 0.0
        self._spoken_lines: deque[str] = deque(maxlen=6)  # Dedup: track last 6 spoken lines
        self._recent_captions: deque[str] = deque(maxlen=5)  # Rolling: last 5 captions (anti-samey)

        # Start the persistent TTS pipeline: consumer (play) + producer (synth).
        # The producer synthesizes ahead of playback — a line is already an mp3
        # by the time the previous line finishes, and synth overlaps other
        # audio (it never takes the playback lock), so nothing waits on it.
        Thread(target=self._tts_play_loop, daemon=True).start()
        Thread(target=self._tts_synth_loop, daemon=True).start()

        # First message lock: blocks AI speak actions until first message finishes
        self._first_message_playing = False

        # Burst state tracking
        self._active_bursts: dict[str, int] = {}  # burst_type -> remaining_turns
        self._burst_counts: dict[int, int] = {}  # corruption_level -> number of bursts fired
        self._burst_cooldown = 0  # turns remaining before next burst can trigger
        self._spam_cooldown = 0  # turns remaining after burst end to ignore spam closes

        # Custom captions

        # Moving popup tracking — did we already speak about moving?
        self._moving_speaking = False

        # Pack-mode level-up announcement tracking (prompt-based TTS)
        self._last_announced_level = self.state.corruption_level

        # Forced view tracking
        self._forced_view_turns_since_last = 0
        self._last_forced_view_time = 0.0  # timestamp of the last FV popup DESPAWN (min-interval clock starts at close, L59)

        # ── Turn-thread stall diagnostics ──
        # The whole AI layer runs in ONE turn thread (gated by _ai_turn_lock).
        # A wedged unbounded call (pocket-tts synth / mpv playback / vision)
        # freezes XP, level-ups, bursts, spam-close, and the AI log at once.
        # These fields let _turn_step() timestamp each stage of a turn, and let
        # _turn_watchdog() (a SEPARATE thread — the turn thread may be the one
        # wedged) log the last stage reached if a turn outlives its budget.
        self._turn_id = 0            # increments once per turn (log correlation)
        self._turn_active = False    # True while a turn thread is running
        self._turn_start = 0.0       # time.time() at turn start
        self._last_step = "idle"     # last named stage the turn thread reached

        # ─── Character card & system prompt ───
        self.character_card = self._load_character_card()
        self.experience_card = self._load_experience_card()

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
            # Pack mode: the pack's own corruption.json is the source of truth.
            # Normalize our floors to cover the pack's level count (so floor
            # references stay safe) but do NOT sync them into the pack.
            self._normalize_floors_to_pack()

        start_level = max(1, min(self.state.corruption_level, self.max_corruption_level))
        if self.pack_mode:
            # Keep the user's configured static turn delay — the pack's corruption
            # path owns the pacing, not our floors. aiTurnDelay is a runtime-only
            # config key (not in the schema), so read it from the raw config.
            static_delay = int(getattr(self.settings, "config", {}).get("aiTurnDelay", 3000))
            self.settings.ai_turn_delay = static_delay
            logging.info(f"Pack corruption mode: using pack's {self.max_corruption_level} levels, delay={self.settings.ai_turn_delay}ms (static)")
        else:
            self.settings.ai_turn_delay = self.corruption_floors[start_level]["delay_ms"]
            logging.info(f"Starting corruption level: {self.state.corruption_level}, initial delay: {self.settings.ai_turn_delay}ms")

        logging.info(f"AI Controller initialized: {len(self.available_images)} images, {len(self.available_videos)} videos, {len(self.available_audio)} audio, {len(self.available_moods)} moods")
        if self.pack_mode:
            logging.info(f"Corruption: pack mode — {self.max_corruption_level} levels from pack's corruption.json (vanilla trigger advances)")
        else:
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

    def _active_mood_themes(self, focus_mood: str = "") -> str:
        """Return a compact block of mood themes for the currently active moods.

        Empty string when the toggle is off or no active mood has a theme.
        L61: capped to the top SCENE_MOOD_CAP by pre-analysis final_intensity
        (the model can't meaningfully react to 25 moods; the dominant few
        carry the content; ties break by name so the cap is deterministic).
        focus_mood (the FV image's own mood) is ALWAYS included, even when it
        ranks below the cap, so a low-intensity-mood forced view keeps the
        context its comment is supposed to center on.
        """
        if not getattr(self.settings, "ai_vision_mood_themes", 1):
            return ""
        active = list(self.pack.active_moods) if self.pack.active_moods else []
        if not active:
            return ""

        def _rank(m: str) -> int:
            return self.pre_analysis_cache.get(m, {}).get("final_intensity", 0)

        ranked = sorted(active, key=lambda m: (-_rank(m), m))
        top = ranked[:SCENE_MOOD_CAP]
        if focus_mood and focus_mood in active and focus_mood not in top:
            top.append(focus_mood)

        lines = []
        for mood in top:
            theme = self.pre_analysis_cache.get(mood, {}).get("theme", "").strip()
            lines.append(f"- {mood}: {theme}" if theme else f"- {mood}")
        if not lines:
            return ""
        return "Active mood themes (what each mood is about):\n" + "\n".join(lines) + "\n"

    def _image_mood_theme(self, img_name: str) -> tuple[str, str]:
        """Return (mood_name, theme) for a given image filename.

        Uses the authoritative mood-to-files mapping (inverted). Returns
        ("", "") if the image isn't mapped to a mood or has no theme.
        """
        mood_files = self._get_mood_files()
        mood = ""
        for m, files in mood_files.items():
            if img_name in files:
                mood = m
                break
        if not mood:
            return ("", "")
        theme = self.pre_analysis_cache.get(mood, {}).get("theme", "").strip()
        return (mood, theme)

    def _mood_content_instruction(self) -> str:
        """Explicit task instruction steering the AI to reference the ACTIVE
        mood's content (not just have it as passive context).

        Returns "" when the toggle is off or no active mood has a theme, so
        prompts stay unchanged in those cases. Language is unisex — it points
        the AI at the user's sex setting rather than using gendered verbs.
        """
        if not getattr(self.settings, "ai_vision_mood_themes", 1):
            return ""
        themes = self._active_mood_themes()
        if not themes.strip():
            return ""
        return (
            "Mood content: The popups on screen are from the active mood(s) listed above. "
            "Talk about the USER and what they are doing to themselves right now — look at "
            "those popups, masturbating to THAT content — instead of generic teasing or "
            "describing the images (no fabric/curves/outfit talk). "
            "Keep it unisex and natural; respect the user's sex setting when describing their body. "
            "Don't name the mood literally — the theme is a content hint for what they're "
            "masturbating to.\n"
        )

    def _recently_said_block(self) -> str:
        """Fixed-size rolling block of our own recent output (voice lines + captions).
        Every prompt is a fresh conversation, so the model only knows what we tell it —
        this is how captions/TTS lines stop repeating themselves. Size never grows:
        the deques are capped (6 voice lines, 5 captions), so the block stays ~150-200
        tokens no matter how long the session runs."""
        parts = []
        with self._tts_lock:
            voice = list(self._spoken_lines)
        if voice:
            parts.append("  voice: " + " / ".join(f'"{v}"' for v in reversed(voice[-6:])))
        captions = list(self._recent_captions)
        if captions:
            parts.append("  captions: " + " / ".join(f'"{c}"' for c in reversed(captions[-5:])))
        if not parts:
            return ""
        return (
            "\nRECENTLY SAID — do NOT repeat these lines or their sentence structure:\n"
            + "\n".join(parts) + "\n"
        )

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


    def _load_experience_card(self) -> "experience_cards.ExperienceCard":
        """Load the selected experience card or return the built-in default.

        Mirrors _load_character_card: the config holds a card NAME, resolved
        against the experiences directory (exact .json, then case-insensitive
        scan by parsed name). A missing/bad card never crashes — it falls back
        to the built-in experience, whose prompts are byte-identical to the
        pre-experience-card engine."""
        from experience_cards import (
            default_experience,
            load_experience_card,
            scan_experience_directory,
        )
        from paths import Data

        card_name = self.settings.ai_experience_card or "default"

        if not card_name or card_name == "default":
            logging.info("Using default experience card")
            return default_experience()

        exp_dir = Data.EXPERIENCES
        if not exp_dir.is_dir():
            exp_dir.mkdir(parents=True, exist_ok=True)

        card_path = exp_dir / f"{card_name}.json"
        if card_path.is_file():
            card = load_experience_card(card_path)
            if card:
                logging.info(f"Loaded experience card: {card.name} ({card_path.name})")
                return card
            # Card loaded but was invalid — fall through

        for c in scan_experience_directory(exp_dir):
            if c.name.lower() == card_name.lower():
                logging.info(f"Loaded experience card: {c.name} ({c.source_file})")
                return c

        logging.warning(f"Experience card '{card_name}' not found, using default")
        return default_experience()


    # ─── Session start TTS ───

    def speak_first_message(self) -> None:
        """Speak the character's first message on session start."""
        if self.settings.ai_tts_enabled and self.character_card.first_message:
            first_msg = self.character_card.first_message
            logging.info(f"Character first message: {first_msg}")
            # Stage 2: first_message flag — the player releases _first_message_playing
            # when THIS item finishes (a failed synth releases it in the producer).
            self._enqueue_tts(first_msg, tag="welcome", first_message=True)
            # Lock: block AI speak actions until first message finishes
            self._first_message_playing = True

    # ---- Behavior tracking API ----

    def record_popup_spawn(self) -> None:
        """Called when a popup is spawned. (Spawn count is no longer tracked.)"""
        pass

    def record_popup_close(self, count_spam: bool = True, left_open: bool = False) -> None:
        """Called when a popup is closed.
        count_spam: True for user-initiated closes — feeds the spam-closing
            timer and re-arms the idle clock. False for auto/timeout closes.
        left_open: True if the popup was on screen 30+ seconds before closing
            — feeds close_rate and the leave-be bonus.
        """
        with self._behavior_lock:
            self.behavior.popups_closed += 1
            if count_spam:
                now = time.time()
                self.behavior.close_times.append(now)
                # Keep only last 30 seconds of close history
                cutoff = now - 30
                self.behavior.close_times = [t for t in self.behavior.close_times if t > cutoff]
                self.behavior.last_active = now
                self.behavior.leave_streak = 0  # L66: a single user close stops the leave-be drip
            if left_open:
                self.behavior.popups_left_open += 1
                if not count_spam:
                    self.behavior.leave_streak += 1  # L66: only TRULY-ignored popups (auto-closed, user never touched) extend the drip; a user close resets instead

    # ---- XP System ----

    def add_xp(self, amount: float, reason: str = "") -> None:
        """Add XP and check for level advancement."""
        # L62: one gate, two booleans — the ⏸ pause and a pending manual-move
        # decision both freeze XP, so no level-up can leak while the user is
        # in control.
        if self.level_locked or self._level_move_pending:
            return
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
        if self.pack_mode:
            # Pack mode: XP keeps accumulating (harmless) but never advances a
            # level — the vanilla trigger (Timed/Popup/Launch/Script) is the only
            # clock that moves state.corruption_level.
            return
        current = self.state.corruption_level
        if current >= self.max_corruption_level:
            return

        threshold = get_xp_threshold(current, self.max_corruption_level,
            mode=getattr(self.settings, "ai_xp_escalation_mode", "escalating"),
            growth_factor=getattr(self.settings, "ai_xp_growth_factor", 12))
        while self.corruption_xp >= threshold and current < self.max_corruption_level:
            current += 1
            self.corruption_xp -= threshold
            # L62: the single choke point for a level change — manual ◀/▶ moves
            # call the same method (reason="manual ..."), so the XP loop and the
            # buttons can never diverge.
            self._advance_to_level(current, "xp")

            # Check next threshold
            threshold = get_xp_threshold(current, self.max_corruption_level,
                mode=getattr(self.settings, "ai_xp_escalation_mode", "escalating"),
                growth_factor=getattr(self.settings, "ai_xp_growth_factor", 12))

    def _advance_to_level(self, new_level: int, reason: str) -> int:
        """L62: the single choke point for a level change.

        The XP loop calls this per crossed level (reason="xp"); a manual ◀/▶
        move calls it once with the target (reason="manual back"/"manual
        forward"). Order inside matters (L60): set the level + swap the delay,
        flush the stale TTS lines, THEN spawn the config/caption threads — they
        enqueue the new-level line under the fresh epoch, so it survives the
        flush.
        """
        self.state.corruption_level = new_level
        self.settings.ai_turn_delay = self.corruption_floors[new_level]["delay_ms"]
        if reason == "xp":
            # A natural level-up clears the manual-move context — it described
            # the previous level. A manual move keeps it: it describes THIS
            # level, and it stays until the level changes again.
            self.state.level_move_context = None
        logging.info(f"━━━ CORRUPTION ADVANCED to Level {new_level}! ({reason}) delay={self.settings.ai_turn_delay}ms")
        # L60: drop pre-flush lines (old level/moods) BEFORE the level caption
        # thread is spawned below — it enqueues the new-level line with the
        # fresh epoch, so it survives the flush.
        self._flush_tts_stale(f"{reason} to {new_level}")
        # Apply floor settings and generate level config + caption async.
        # Same event handshake as the startup spawn: the caption waits until
        # the config thread has applied the level's active moods.
        self._apply_floor(new_level)
        level_applied = Event()
        Thread(target=self._generate_level_config, args=(new_level, level_applied), daemon=True).start()
        Thread(target=self._generate_level_caption, args=(new_level, level_applied), daemon=True).start()
        return new_level

    def toggle_level_lock(self) -> None:
        """L62: the ⏸/▶ button — freeze or resume ALL XP (every source).

        Pure local state: the gate lives at the top of add_xp(), so a locked
        level can never advance no matter what fires (turns, spam closes,
        bonuses). The bar widget mirrors the glyph from the flag.
        """
        self.level_locked = not self.level_locked
        logging.info(f"Level controls: XP {'FROZEN (locked)' if self.level_locked else 'RESUMED (unlocked)'}")

    def manual_level_move(self, direction: str) -> None:
        """L62: a ◀ or ▶ press — the character judges the move, speaks her
        verdict FIRST, and the bar only moves when her line has finished.

        Choreography (the epoch rule, L60-compatible):
          1. Guard: same-level clamp / pending re-entry / pack mode.
          2. Set _level_move_pending — the XP freeze covers the WHOLE
             sequence (judgment + speech), so nothing else can advance
             mid-announcement.
          3. Judgment: short AI task (dest="level_move") — (line, allow).
          4. Speech: enqueue the line. Its on_done fires when playback
             finishes (or immediately if the line was dropped/TTS is off) —
             only THEN does the move land, so she finishes talking before the
             bar changes, and the L60 flush inside _advance_to_level runs
             strictly after her line is done.
          5. Landing: _advance_to_level (allow) + xp reset + move context,
             or a denial log (deny). Either way the pending flag is cleared.

        Runs in its own daemon thread: the AI round-trip (up to ~60s) must
        never block the Tk callback thread that pressed the button.
        """
        if self.pack_mode:
            logging.info(f"Level controls: ◀/▶ are a dynamic-mode feature — pack mode keeps its vanilla progression")
            return
        current = self.state.corruption_level
        if self._level_move_pending:
            logging.info(f"Level move ignored — a move to/from another level is still in flight (now at {current})")
            return
        if direction == "back":
            target = current - 1
            if target < 1:
                return
        elif direction == "forward":
            target = current + 1
            if target > self.max_corruption_level:
                return
        else:
            logging.warning(f"Level controls: unknown direction {direction!r}")
            return

        self._level_move_pending = True
        # FV pattern: the AI round-trip (up to ~60s) must never block the Tk
        # callback thread that pressed the button — worker thread.
        Thread(target=self._level_move_worker, args=(direction, target, current), daemon=True).start()

    def _level_move_worker(self, direction: str, target: int, current: int) -> None:
        """L62: the judgment + speech + landing half of a manual move.

        Runs on a daemon thread (see manual_level_move). Either path lands
        exactly once: the TTS on_done (player thread, when her line finishes)
        or the immediate _land (TTS off / no line / not accepted).
        """
        line, allow = "", True
        try:
            line, allow = self._generate_level_move_judgment(direction, target)

            def _land() -> None:
                try:
                    if allow:
                        self._advance_to_level(target, f"manual {direction}")
                        with self._xp_lock:
                            self.corruption_xp = 0
                        self.state.level_move_context = {
                            "direction": direction,
                            "from": current,
                        }
                        logging.info(f"Level move {direction} ALLOWED — landed on level {target}")
                    else:
                        logging.info(f"Level move {direction} DENIED by the character — staying at level {current}")
                finally:
                    self._level_move_pending = False

            # Speech-first: if TTS is on and the line queued, the move lands
            # when her line finishes playing. Otherwise land right away.
            if line and self.settings.ai_tts_enabled and self._enqueue_tts(
                line, tag="level_move", priority=True, on_done=_land
            ):
                logging.info("Level move: speaking the verdict — the bar moves when the line finishes")
            else:
                _land()
        except Exception as e:
            # Judgment swallows its own exceptions, but if anything unexpected
            # still slips through, never leave XP frozen.
            logging.warning(f"Level move {direction} aborted: {e} — releasing the XP freeze")
            self._level_move_pending = False

    def _apply_floor(self, level: int) -> None:
        """Apply minimum floor settings for a corruption level."""
        if self.pack_mode:
            # Pack mode: the pack's own per-level settings are applied by the
            # vanilla apply_corruption_level — don't push our floors on top.
            return
        floor = self.corruption_floors[level]
        # Ensure settings meet minimums
        self.settings.image_chance = max(self.settings.image_chance, floor["popupMod"])
        self.settings.video_chance = max(self.settings.video_chance, floor["vidMod"])
        self.settings.audio_chance = max(self.settings.audio_chance, floor["audioMod"])
        self.settings.prompt_chance = max(self.settings.prompt_chance, floor["promptMod"])
        self.settings.subliminal_chance = max(self.settings.subliminal_chance, floor["capPopChance"])
        # Exact per-level values keyed on special_type (same logic as _apply_level_config) —
        # must be able to LOWER, not just ratchet up, or a failed AI call carries the
        # previous special level's 100% forward.
        special_type = floor.get("special_type", "normal")
        if special_type == "denial":
            self.settings.denial_chance = 100
            self.settings.hypno_chance = 0
        elif special_type == "hypno":
            self.settings.hypno_chance = 100
            self.settings.denial_chance = 0
        else:  # normal — exact floor value, so a prior hypno level's 100% resets
            self.settings.denial_chance = 0
            self.settings.hypno_chance = floor["hypnoChance"]
        self.settings.notification_chance = max(self.settings.notification_chance, floor["notificationChance"])
        self.settings.moving_chance = max(self.settings.moving_chance, floor["movingChance"])
        self.settings.video_volume = max(self.settings.video_volume, floor["videoVolume"])
        self.settings.audio_volume = max(self.settings.audio_volume, floor["audioVolume"])
        # Turn delay snaps to this level's Delay Curve target immediately
        # (unconditional, not ratcheted — the AI may go faster or slower
        # within the band each level, and backward moves restore the slower
        # target). The async AI level-config call then fine-tunes within
        # the [user min, level curve target] band.
        self.settings.ai_turn_delay = floor["delay_ms"]
        if floor["buttonless"]:
            self.settings.buttonless = True
        if floor["timeoutPopups"]:
            self.settings.timeout_enabled = True
            self._apply_timeout_to_existing()
        if floor["panicDisabled"]:
            self.settings.panic_disabled = True
        # L69: the floor's mood pool applies SYNCHRONOUSLY with the level move
        # — XP level-ups and manual ◀/▶ moves both land the mood instantly
        # (single-mood levels are correct at once; mixed levels get the floor
        # pool now, and the async AI config may still curate on first visit).
        # This also fixes the config-failure path: the moods are applied
        # before the config thread runs, so a failed AI call can no longer
        # strand a level on the previous level's moods.
        if floor.get("active_moods"):
            self.pack.active_moods = set(floor["active_moods"])
            self._moods_applied_for_level = level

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
                logging.info("Buttonless burst ended — generating end tease")
                # Stage 2: "buttons are back" JUMPS the TTS queue (priority) and
                # the screen clears WHEN the line plays (on_play) — voice and
                # button-restore sync, and the turn thread never blocks on the
                # AI generation (no ready-event wait). The burst re-arm cooldown is
                # set NOW (deterministic); the spam close-cooldown lives in the
                # callback since it guards the closes the callback performs.
                self._burst_cooldown = 8
                def on_burst_end_play():
                    self.settings.buttonless = False
                    self.settings.clickthrough_enabled = False  # Restore clickability
                    self.settings.timeout_enabled = False
                    self.settings.moving_chance = 0
                    # Close all popups — skip recording close times to avoid false spam XP
                    self.state.close_all_popups(silent=True)
                    # Spam cooldown so the force-close (or lingering closes) don't award spam XP
                    self._spam_cooldown = 8
                    logging.info("Buttonless burst END (settings reset + popups closed at playback)")
                if self.settings.ai_tts_enabled:
                    user_sex = getattr(self.settings, "user_sex", "not_set")
                    fallback = "Buttons are back~ Close them all now, baby~" if user_sex == "girl" else "Buttons are back~ Close them all now~"
                    Thread(target=self._generate_burst_tts,
                           args=("end", fallback),
                           kwargs={"on_play": on_burst_end_play}, daemon=True).start()
                else:
                    # TTS off: state applies at event time (old behavior)
                    on_burst_end_play()


    # TTS pipeline constants
    _TTS_QUEUE_MAX = 6  # max lines queued for synthesis (backpressure vs the producer)
    _READY_MAX = 6      # max synthesized files awaiting playback
    _TTS_GAP_SECONDS = 0.3

    def _enqueue_tts(self, text: str, *, tag: str = "ai", first_message: bool = False,
                     priority: bool = False, on_play: Any = None, on_done: Any = None) -> bool:
        """Enqueue a line for the synth-ahead TTS pipeline. No overlap of audio.
        While the first message is playing, AI speak actions are silently skipped.

        The producer synthesizes the line in the background (overlapping whatever
        is playing), so the voice is ready by the time it is due — and nothing
        blocks on synthesis.

        Stage 2: `tag` identifies the line's source in logs (burst_start, level,
        forced_tts, ...); `priority` lines jump the queue to play next; `on_play`
        fires in the player thread when the line STARTS playing (event state
        changes sync with the voice); `on_done` fires when playback finishes.

        L62: returns True when the line was accepted (it will play, and on_done
        will fire at playback end), False when it was skipped (first-message
        gate, empty text, duplicate) — callers that hang state on on_done run
        their fallback immediately on False. A line dropped from a full queue
        fires its on_done here, so no caller can ever freeze.
        """
        # Skip AI speak actions while first message is still playing
        if self._first_message_playing and not first_message:
            return False

        with self._tts_lock:
            if not text:
                return False

            text = text.strip()
            if text in self._spoken_lines or any(p.text == text for p in self._tts_queue):
                return False

            # Cap the work queue — drop oldest if full (T2: visible warning so a
            # clogging queue is diagnosable, not silent). The ready buffer is
            # backpressured by the producer instead. L62: the dropped line will
            # never play — fire its on_done so its state (the level-move freeze)
            # can't hang.
            dropped = None
            if len(self._tts_queue) >= self._TTS_QUEUE_MAX:
                dropped = self._tts_queue.popleft()
                logging.warning(f"TTS queue full (≥{self._TTS_QUEUE_MAX}), dropped oldest: {dropped.text[:40]}...")

            self._spoken_lines.append(text)
            self._tts_queue.append(_PendingTts(text=text, tag=tag, first_message=first_message,
                                               priority=priority, on_play=on_play, on_done=on_done,
                                               epoch=self._tts_epoch))
        if dropped is not None and dropped.on_done is not None:
            self._fire_tts_on_done(lambda: dropped.on_done())
        return True

    def _fire_tts_on_done(self, cb: Any) -> None:
        """L62: fire a caller's on_done callback safely from any thread.

        A dropped/skipped TTS line will never play, so any state a caller hung
        on on_done (the level-move XP freeze, burst resets) must still be
        released — on a daemon thread with try/except, so a callback bug can't
        wedge the TTS pipeline or the caller.
        """
        if cb is None:
            return

        def _run() -> None:
            try:
                cb()
            except Exception as e:  # noqa: BLE001 - callback must never kill the worker
                logging.warning(f"TTS on_done callback failed: {e}")

        Thread(target=_run, daemon=True).start()

    def _fire_tts_on_play(self, cb: Any) -> None:
        """L68b: fire a caller's on_play callback safely when its line is
        DROPPED before it ever plays. A dropped line never reaches playback,
        so any state a caller hung on on_play (the buttonless burst start/end)
        must still land — on a daemon thread with try/except, so a callback
        bug can't wedge the flush/worker. Mirrors _fire_tts_on_done; the two
        burst callbacks (settings flips + close_all_popups) already run on a
        background thread in the normal player path, so this adds no new
        threading. on_play then fires EXACTLY once per line: at playback start
        if it plays, or here if it's dropped (flush / synth-discard /
        player-epoch-discard — each line is dropped at only one of those).
        """
        if cb is None:
            return

        def _run() -> None:
            try:
                cb()
            except Exception as e:  # noqa: BLE001 - callback must never kill the worker
                logging.warning(f"TTS on_play callback (dropped line) failed: {e}")

        Thread(target=_run, daemon=True).start()

    def _flush_tts_stale(self, reason: str) -> None:
        """Drop every queued/synthesized TTS line — they describe the
        pre-level-up state (level/moods as of generation time). The level-up
        line and the level caption are enqueued AFTER this flush (AI call /
        level_applied handshake), so they carry the new epoch and survive.
        Lines still mid-synth are discarded by the synth loop's epoch check.
        Releases the first-message speak gate if its line was dropped
        unplayed (same rule as the synth-failure paths — without this the AI
        would go silent forever)."""
        with self._tts_lock:
            had_first = any(p.first_message for p in self._tts_queue)
            # L68b: a dropped line never plays — fire any caller's on_play (the
            # buttonless burst start/end) so its state still lands. Each pending
            # line is dropped at exactly one point (here, or the synth/player
            # epoch-discard), so on_play fires exactly once per line.
            for p in self._tts_queue:
                if p.on_play is not None:
                    self._fire_tts_on_play(p.on_play)
            self._tts_queue.clear()
            self._tts_epoch += 1
        with self._ready_lock:
            ready_items = list(self._ready)
            self._ready.clear()
        # L68b: same as the queue path above — a ready line that never plays
        # still fires its on_play (burst state) so the drop doesn't strand it.
        for r in ready_items:
            if r.on_play is not None:
                self._fire_tts_on_play(r.on_play)
        # Unlink OUTSIDE the lock: file I/O under _ready_lock would hold up the
        # synth loop's backpressure check (it polls the lock in a tight loop).
        for r in ready_items:
            if r.first_message:
                had_first = True
            try:
                os.unlink(r.file_path)
            except OSError:
                pass
        if had_first and self._first_message_playing:
            self._first_message_playing = False
            logging.info("TTS flush: first-message gate released (line dropped unplayed)")
        logging.info(f"TTS flush ({reason}): dropped stale queue+ready lines (epoch {self._tts_epoch - 1} -> {self._tts_epoch})")

    def _tts_play_loop(self) -> None:
        """Persistent TTS player (consumer) — plays finished audio files in order.

        Stage 1: this no longer synthesizes. The producer (_tts_synth_loop)
        turns queued TEXT into files in the background (overlapping whatever
        is playing); this loop just plays them. Because a line is usually
        already an mp3 by the time the previous one ends, voices land
        back-to-back with no synth wait between them.

        T2 resilience: the per-item body is try/except'd so a single bad item
        (a failing playback) logs and the loop continues instead of dying. A
        dead player would clog _wait_tts_drained() (30s cap) and the queue.
        """
        while True:
            # Wait while forced view is playing to prevent overlap
            if self._forced_view_playing:
                time.sleep(0.1)
                continue

            with self._ready_lock:
                item = self._ready.popleft() if self._ready else None
            if item is None:
                time.sleep(0.1)
                continue

            # L60: final line of defense for a stale file. Two interleavings are
            # closed upstream: (A) synth appended BEFORE the flush's ready-clear —
            # the flush's clear+unlink catches it; (B) the flush's epoch increment
            # landed BEFORE synth's epoch read — synth's stale check discards it.
            # One residual remains: synth read the old epoch, the flush ran, THEN
            # synth appended. A stale file can only exist if it slipped that way —
            # drop it instead of playing a line about the old level.
            if item.epoch < self._tts_epoch:
                logging.info(f"TTS worker: stale epoch line dropped ({item.tag}, epoch {item.epoch} < {self._tts_epoch})")
                # L68b: dropped before playback — fire on_play (burst state) so
                # the discard doesn't strand the buttonless burst. (on_done
                # fires only at playback end, which this line never reaches —
                # no caller hangs state on a burst line's on_done.)
                if item.on_play is not None:
                    self._fire_tts_on_play(item.on_play)
                try:
                    os.unlink(item.file_path)
                except OSError:
                    pass
                if item.first_message:
                    self._first_message_playing = False
                time.sleep(0.1)
                continue

            logging.debug(f"TTS worker: start ({item.tag})")
            self._tts_inflight = True
            item_start = time.time()
            try:
                # Stage 2: fire the item's on_play callback at playback start —
                # event state (burst buttons, popup clear) syncs with the voice.
                # Runs in the player thread; try/except'd (T2) so a callback
                # failure can't kill the player.
                if item.on_play:
                    try:
                        item.on_play()
                        logging.debug(f"TTS worker: on_play fired ({item.tag})")
                    except Exception as e:
                        logging.warning(f"TTS worker: on_play failed ({item.tag}, {e})")
                self._play_tts_file(item.file_path)
                logging.debug(f"TTS worker: done (+{time.time() - item_start:.1f}s)")
            except Exception as e:
                # T2: a bad item must not kill the player — log and keep going.
                logging.warning(f"TTS worker: item failed (+{time.time() - item_start:.1f}s, {e})")
            finally:
                self._tts_inflight = False
            # Small gap between TTS lines to prevent audio driver overlap
            time.sleep(self._TTS_GAP_SECONDS)
            try:
                os.unlink(item.file_path)
            except OSError:
                pass
            if item.first_message:
                # First message is done — unlock AI speak actions
                self._first_message_playing = False
            # Stage 2: fire on_done at playback end (reserved hook — no items
            # use it yet; e.g. a future "burst fully over" state).
            if item.on_done:
                try:
                    item.on_done()
                    logging.debug(f"TTS worker: on_done fired ({item.tag})")
                except Exception as e:
                    logging.warning(f"TTS worker: on_done failed ({item.tag}, {e})")

    def _play_tts_file(self, tmp_path: str) -> None:
        """Play a generated MP3; the playback lock guarantees one audio source at a time (queue worker, forced view, burst)."""
        from audio_playback import play_audio_file

        # Mark busy first so _wait_tts_idle() sees us before we block on the lock.
        with self._tts_active_lock:
            self._tts_active_count += 1
        try:
            # Synthesis already ran in each caller's thread; only the actual
            # emission is serialized here, so lines stay back-to-back.
            # T3: cap playback at 600s so a wedged mpv (libmpv-2.dll) can't hold
            # _tts_playback_lock — and every caller that waits on it — forever.
            # 600s keeps long, slow TTS lines fully intact (no mid-line cutoffs).
            with self._tts_playback_lock:
                play_audio_file(tmp_path, volume=self.settings.ai_tts_volume, timeout=600)
        finally:
            with self._tts_active_lock:
                self._tts_active_count -= 1

    def _wait_tts_idle(self, timeout: float = 30.0) -> None:
        """Block until no TTS source is playing (worker line OR forced view), up to timeout."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._tts_active_lock:
                active = self._tts_active_count > 0
            if not active and not self._forced_view_playing:
                return
            time.sleep(0.1)

    def _wait_tts_drained(self, timeout: float = 30.0) -> None:
        """Block until the whole TTS pipeline is caught up, up to timeout.

        Stage 1: waits until the synth producer has processed every enqueued
        line AND the play loop has finished playing them — pending voices land
        in front of the forced view, nothing is dropped. Bounded: a stuck
        pipeline logs + the forced view proceeds (its popup/audio still play)."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._tts_lock:
                queued = len(self._tts_queue)
            with self._ready_lock:
                ready = len(self._ready)
            with self._tts_active_lock:
                active = self._tts_active_count > 0
            if queued == 0 and ready == 0 and not active and not self._forced_view_playing and not self._tts_inflight:
                return
            time.sleep(0.1)
        logging.warning(f"TTS drained after {timeout:.0f}s — pipeline still busy, proceeding anyway")

    def _clean_tts_symbols(self, text: str) -> str:
        """Replace user-configured symbols with a pause (period) before TTS synthesis.

        `aiTtsCleanupSymbols` is a comma-separated list (default '~'). The comma is
        the delimiter and is never itself a cleanup target. Blank field = no cleanup.
        Multi-character tokens work literally.
        """
        raw = getattr(self.settings, "ai_tts_cleanup_symbols", None)
        if raw is None:  # setting missing (pre-migration config) -> default tilde
            raw = "~"
        for sym in (s.strip() for s in raw.split(",")):
            if sym:
                text = text.replace(sym, ".")
        return text

    def _tts_synth_loop(self) -> None:
        """Persistent TTS synth loop (producer) — turns queued text into audio files.

        Stage 1: synthesizes in the background, overlapping whatever is
        currently playing (it never takes the playback lock). So a line is
        ready as an mp3 within a few seconds of the LLM writing it — even
        while playback is a minute behind or a forced view is showing — and
        nothing ever blocks on synthesis. The forced-view pause no longer
        stalls it, because synth and playback are decoupled.

        Backpressure: when the ready buffer is full the producer blocks until
        the player frees a slot (bounded), so we never grow unbounded.

        T2 resilience: the per-item body is try/except'd — one bad item logs
        and the loop continues. T3 boundedness is preserved per engine inside
        _synthesize (a wedged engine can't hold this loop forever).
        """
        while True:
            with self._tts_lock:
                # Stage 2: a priority line (burst start/end) jumps the queue —
                # synthesize it first so it can play next.
                item = None
                if self._tts_queue:
                    for i, p in enumerate(self._tts_queue):
                        if p.priority:
                            item = p
                            del self._tts_queue[i]
                            break
                    if item is None:
                        item = self._tts_queue.popleft()
            if item is None:
                time.sleep(0.1)
                continue

            # Backpressure: wait for a free slot in the ready buffer (bounded).
            deadline = time.time() + 120.0
            while time.time() < deadline:
                with self._ready_lock:
                    if len(self._ready) < self._READY_MAX:
                        break
                time.sleep(0.1)
            else:
                logging.warning(f"TTS synth: ready buffer full for 120s — dropping '{item.text[:40]}...'")
                continue

            logging.debug(f"TTS synth: start ({len(item.text)} chars)")
            synth_start = time.time()
            try:
                path = self._synthesize(item.text)
                if path:
                    stale_after_flush = item.epoch < self._tts_epoch
                    if stale_after_flush:
                        # L60: a level-up flushed while this pre-flush line was
                        # being synthesized — discard the file, never play it.
                        if item.first_message:
                            self._first_message_playing = False
                        # L62: the line will never play — fire on_done so a
                        # caller waiting on it (the level-move XP freeze) can't
                        # hang.
                        if item.on_done is not None:
                            self._fire_tts_on_done(lambda: item.on_done())
                        # L68b: ...and fire on_play so its event-state change
                        # (buttonless burst start/end) still lands.
                        if item.on_play is not None:
                            self._fire_tts_on_play(item.on_play)
                    else:
                        with self._ready_lock:
                            if item.priority:
                                # Stage 2: jump to the front of the ready buffer so
                                # the priority line plays NEXT (before queued lines).
                                self._ready.appendleft(_ReadyTts(tag=item.tag, file_path=path,
                                                                 first_message=item.first_message,
                                                                 priority=item.priority,
                                                                 on_play=item.on_play,
                                                                 on_done=item.on_done,
                                                                 epoch=item.epoch))
                            else:
                                self._ready.append(_ReadyTts(tag=item.tag, file_path=path,
                                                             first_message=item.first_message,
                                                             priority=item.priority,
                                                             on_play=item.on_play,
                                                             on_done=item.on_done,
                                                             epoch=item.epoch))
                    if stale_after_flush:
                        try:
                            os.unlink(path)
                        except OSError:
                            pass
                        logging.info(f"TTS synth: stale line dropped after flush ({item.tag})")
                    else:
                        logging.debug(f"TTS synth: ready {item.tag} (+{time.time() - synth_start:.1f}s)")
                else:
                    logging.debug(f"TTS synth: skipped/failed (+{time.time() - synth_start:.1f}s)")
                    if item.first_message:
                        # L47i: a failed first-message synth must not silence the AI
                        # forever — release the speak gate (the player only releases
                        # items it actually plays).
                        self._first_message_playing = False
                        logging.info("TTS synth: first message failed — speak gate released")
                    # L62: the line will never play — fire on_done (same
                    # guarantee as the stale-drop path above).
                    if item.on_done is not None:
                        self._fire_tts_on_done(lambda: item.on_done())
            except Exception as e:
                # T2: a bad item must not kill the producer — log and keep going.
                logging.warning(f"TTS synth: item failed (+{time.time() - synth_start:.1f}s, {e})")
                if item.first_message:
                    self._first_message_playing = False
                    logging.info("TTS synth: first message errored — speak gate released")
                # L62: synth threw — the line will never play, fire on_done.
                if item.on_done is not None:
                    self._fire_tts_on_done(lambda: item.on_done())

    def _synthesize(self, text: str) -> str | None:
        """Synthesize text with the selected TTS engine and return the audio file path.

        Stage 1: the synth half of the old _speak_tts_sync — no playback here.
        The returned file is owned by the player, which unlinks it after
        playback. Returns None if no engine is enabled or synthesis fails.
        """
        import tempfile

        fd, tmp_path = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)

        text = self._clean_tts_symbols(text)

        # Determine which engine to use — NO fallback, whichever is enabled is the one
        use_pocket = self.settings.ai_pocket_tts_enabled
        use_audiocpp = self.settings.ai_audiocpp_enabled
        use_edge = self.settings.ai_edge_tts_enabled

        # If neither is explicitly enabled, skip TTS silently
        if not use_pocket and not use_audiocpp and not use_edge:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            return None

        start = time.time()

        if use_pocket:
            try:
                from pocket_tts_engine import get_engine

                builtin_voice = getattr(self.settings, "ai_pocket_tts_builtin_voice", "") or "alba"
                clone_voice = getattr(self.settings, "ai_pocket_tts_clone_voice", "") or ""
                voice_file = getattr(self.settings, "ai_pocket_tts_voice_file", "") or ""
                voice_source = getattr(self.settings, "ai_pocket_tts_voice_source", "") or "builtin"
                cleanup_symbols = getattr(self.settings, "ai_tts_cleanup_symbols", "~")
                engine = get_engine(builtin_voice=builtin_voice, clone_voice=clone_voice, voice_file=voice_file, voice_source=voice_source, cleanup_symbols=cleanup_symbols)

                # T3: bound the inference (a wedged GPU/CUDA call would otherwise
                # hold the engine lock — and this thread — indefinitely).
                done, syn = self._run_bounded(engine.synthesize, text, tmp_path, timeout=90, what="TTS [pocket-tts] synth")
                if isinstance(syn, Exception):
                    raise syn
                if done and syn:
                    elapsed = time.time() - start
                    logging.info(f"TTS [pocket-tts]: synthesized in {elapsed:.2f}s")
                    return tmp_path
                else:
                    elapsed = time.time() - start
                    logging.warning(f"TTS [pocket-tts]: synthesis failed in {elapsed:.2f}s")
            except Exception as e:
                elapsed = time.time() - start
                logging.warning(f"TTS [pocket-tts]: error after {elapsed:.2f}s — {e}")
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

        # audio.cpp path — remote audiocpp_server (user-hosted)
        if use_audiocpp:
            try:
                from audiocpp_client import synthesize
                from paths import Data

                url = getattr(self.settings, "ai_audiocpp_server_url", "") or "http://127.0.0.1:8080"
                model = getattr(self.settings, "ai_audiocpp_model", "") or "pocket-tts"
                voice = getattr(self.settings, "ai_audiocpp_voice", "") or ""
                src = getattr(self.settings, "ai_audiocpp_voice_source", "") or "builtin"
                clone = getattr(self.settings, "ai_audiocpp_clone_voice", "") or ""
                transcript = getattr(self.settings, "ai_audiocpp_clone_transcript", "") or ""
                # Style controls — each gated by its own enable flag; off = field never sent
                speed = float(getattr(self.settings, "ai_audiocpp_speed", 1.0) or 1.0) if getattr(self.settings, "ai_audiocpp_speed_enabled", 0) else None
                temp = float(getattr(self.settings, "ai_audiocpp_temperature", 1.0) or 1.0) if getattr(self.settings, "ai_audiocpp_temperature_enabled", 0) else None
                instr = (getattr(self.settings, "ai_audiocpp_instruction", "") or "").strip() if getattr(self.settings, "ai_audiocpp_instruction_enabled", 0) else ""
                clone_ref = str(Data.CLONES_DIR / clone) if (src == "clone" and clone) else None
                if clone_ref and not os.path.isfile(clone_ref):
                    logging.warning(f"TTS [audiocpp]: clone sample not found: {clone_ref}")
                    clone_ref = None
                # audio.cpp synthesizes WAV (not MP3) — use a .wav temp file so
                # the client writes straight to the final path with no rename.
                fd2, wav_path = tempfile.mkstemp(suffix=".wav")
                os.close(fd2)
                done, ac = self._run_bounded(
                    lambda: synthesize(url, model, voice, text, wav_path,
                                       clone_ref_path=clone_ref, reference_text=transcript,
                                       speed=speed, temperature=temp, instruction=instr),
                    timeout=90, what="TTS [audiocpp] synth")
                if isinstance(ac, Exception):
                    raise ac
                if done and ac:
                    elapsed = time.time() - start
                    logging.info(f"TTS [audiocpp]: synthesized in {elapsed:.2f}s")
                    return wav_path
                else:
                    elapsed = time.time() - start
                    logging.warning(f"TTS [audiocpp]: synthesis failed in {elapsed:.2f}s")
                    try:
                        os.unlink(wav_path)
                    except OSError:
                        pass
            except Exception as e:
                elapsed = time.time() - start
                logging.warning(f"TTS [audiocpp]: error after {elapsed:.2f}s — {e}")

        # Edge-TTS path
        if use_edge:
            try:
                import edge_tts  # lazy: optional dep — a missing package shouldn't kill TTS

                voice = getattr(self.settings, "ai_tts_voice", None) or "en-US-AvaMultilingualNeural"

                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    communicate = edge_tts.Communicate(text, voice)
                    loop.run_until_complete(communicate.save(tmp_path))
                finally:
                    loop.close()

                elapsed = time.time() - start
                logging.info(f"TTS [edge-tts]: synthesized in {elapsed:.2f}s")
                return tmp_path
            except Exception as e:
                elapsed = time.time() - start
                logging.warning(f"TTS [edge-tts]: error after {elapsed:.2f}s — {e}")

        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        return None

    # ---- Forced TTS ----


    def _check_forced_tts(self) -> None:
        """Forced TTS — generates a unique line from the AI every N turns (async).
        Also enforces a minimum time interval between fires to prevent spam at high corruption levels.
        Skipped entirely when the TTS voice toggle is off (same gate as every other TTS path).
        """
        if not self.settings.ai_tts_enabled:
            return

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
        """Return (tier_num, special_context) based on corruption level.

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
            tier_num = 1
        elif progress < 0.35:
            tier_num = 2
        elif progress < 0.55:
            tier_num = 3
        elif progress < 0.75:
            tier_num = 4
        elif progress < 0.90:
            tier_num = 5
        else:
            tier_num = 6

        # Check if this is a special level
        special_context = ""
        floor = self.corruption_floors.get(level, {})
        special_type = floor.get("special_type", "normal")
        if special_type == "denial":
            special_context = "denial"
        elif special_type == "hypno":
            special_context = "hypno"

        return (tier_num, special_context)
    def _user_anatomy(self) -> dict:
        """Full picture of the user's anatomy: cock/testicles/pussy/breasts dict.

        Explicit picks (including "none" — a real, positive statement the
        model can read) are kept as-is. Any part never picked ("not_set") is
        inferred from the sex setting, so the model ALWAYS gets a complete,
        explicit anatomy statement — never "not_set", never an omission for
        it to guess (the guess was the male default). Trans-safe: a girl with
        both simply has both fields explicitly set."""
        sex = self.settings.user_sex or "not_set"
        values = {
            "cock": self.settings.user_cock_size or "not_set",
            "testicles": self.settings.user_testicle_size or "not_set",
            "pussy": self.settings.user_pussy or "not_set",
            "breasts": self.settings.user_breast_size or "not_set",
        }
        if sex == "girl":
            defaults = {"pussy": "tight", "cock": "none", "testicles": "none", "breasts": "none"}
        elif sex == "boy":
            defaults = {"pussy": "none", "cock": "solid", "testicles": "modest", "breasts": "none"}
        else:  # sex never picked — neutral, fabricates nothing
            defaults = {"pussy": "none", "cock": "solid", "testicles": "modest", "breasts": "none"}
        for field, value in list(values.items()):
            if value == "not_set":
                values[field] = defaults[field]
        return values

    def _user_descriptor_line(self) -> str:
        """Natural anatomy sentence: 'The user is a GIRL with a TIGHT PUSSY and
        MASSIVE BREASTS.' — used in every AI/TTS prompt (level caption, level
        config, all TTS voice lines). Positive + complete, no key=value, no
        "none": the model never sees tokens for parts it lacks (e.g. the word
        'cock' in a girl's prompt), so there is nothing to default to. Trans-safe:
        a girl with both simply has both stated."""
        sex = self.settings.user_sex or "not_set"
        anatomy = self._user_anatomy()
        sex_word = {"girl": "GIRL", "boy": "BOY"}.get(sex, "PERSON")
        parts = []
        if anatomy["pussy"] != "none":
            parts.append(f"a {anatomy['pussy'].upper()} PUSSY")
        if anatomy["cock"] != "none":
            parts.append(f"a {anatomy['cock'].upper()} COCK")
        if anatomy["testicles"] != "none":
            parts.append(f"{anatomy['testicles'].upper()} BALLS")
        if anatomy["breasts"] != "none":
            parts.append(f"{anatomy['breasts'].upper()} BREASTS")
        if not parts:
            return f"The user is a {sex_word}."
        joined = " and ".join(parts[-2:]) if len(parts) > 1 else parts[0]
        if len(parts) > 2:
            joined = ", ".join(parts[:-2]) + ", " + joined
        return f"The user is a {sex_word} with {joined}."

    def _nickname_line(self) -> str:
        """Nickname line with the standard ~33% roll (fresh per call).
        Empty when the user has no nicknames or the roll fails."""
        user_nicknames = self.settings.user_nicknames or ""
        nicknames = [n.strip() for n in user_nicknames.split(",") if n.strip()]
        if nicknames and random.random() < 0.33:
            return f"Nicknames: {', '.join(nicknames)}"
        return ""

    def _how_you_speak_block(self) -> str:
        """Few-shot grounding: 1-2 randomly picked character dialogue examples
        under a 'How you speak' header. Empty string when the card has no
        usable examples."""
        examples = self.character_card.examples or []
        if not examples:
            return ""
        num = min(len(examples), 2)
        selected = random.sample(examples, num)
        lines = []
        for ex in selected:
            assistant_part = ex.get("assistant", ex.get("to", ""))
            if assistant_part:
                lines.append(f"  You: {assistant_part}")
        if not lines:
            return ""
        return "## How you speak (examples)\n" + "\n".join(lines)

    def _user_note_block(self, dest: str = "") -> str:
        """Render the '## User Note' section: the global note (aiUserDescription,
        injected everywhere) plus every targeted injection (aiPromptInjections
        JSON list of {"text", "dests"}) whose dests include the current trigger.
        `dest` identifies the calling trigger ("caption", "level_up",
        "forced_view", "forced_tts", "burst", "spam_close"); "" (no routing info)
        matches nothing, so only the global note renders. Unparseable JSON or
        malformed entries are skipped silently (config-tolerant). Empty string
        when nothing applies — the section is then never appended."""
        parts: list[str] = []
        injection = (self.settings.ai_user_description or "").strip()
        if injection:
            parts.append(injection)
        raw = (self.settings.ai_prompt_injections or "").strip()
        if raw:
            try:
                entries = json.loads(raw)
            except (ValueError, TypeError):
                entries = []
            if isinstance(entries, list):
                for e in entries:
                    if not isinstance(e, dict):
                        continue
                    text = (e.get("text") or "").strip()
                    dests = e.get("dests") or []
                    if text and isinstance(dests, list) and dest in dests:
                        parts.append(text)
        if not parts:
            return ""
        return "## User Note\n" + "\n\n".join(parts)

    def build_session_prompt(self, task_text: str, popup_count: int | None = None, level: int | None = None, dest: str = "", focus_mood: str = "") -> str:
        """Assemble the full centralized system prompt for one AI/TTS trigger.

        Every section is computed fresh and appended ONLY when it has content,
        so a sparse session (no card, no nicknames, no mood, no recent history)
        yields a short prompt with no dead sections. The trigger's task text is
        always the LAST thing the model reads, after a '---' separator — so the
        model never mistakes context for instructions, and each trigger's JSON
        contract stays verbatim at the bottom.

        `level` (optional): the corruption level to render in the Session State
        block. Pass the NEW level explicitly for the level-up caption (the state
        may not be updated yet); leave it None for every other trigger and it
        falls back to the live state level.

        `popup_count` (optional): the current popup count, rendered as a
        'Popups: N' line inside the Session State block when provided.

        `focus_mood` (optional, L61): the mood to force-include in the scene
        block even when the intensity cap would drop it — the forced view
        passes the FV image's own mood so a low-intensity FV keeps the theme
        its comment is supposed to center on.
        """
        sections: list[str] = [self.experience_card.preamble()]

        # Character Identity — name + personality + description + scenario +
        # creator_notes. Examples are EXCLUDED here; they are injected
        # separately under "How you speak" (1-2 random) so the model treats
        # them as style, not canon.
        card = self.character_card
        if card is not None:
            overlay = card.system_prompt_overlay(include_examples=False)
            if overlay:
                sections.append(overlay)

        # How you speak — 1-2 random dialogue examples (few-shot grounding).
        # The block self-headers with "## How you speak (examples)".
        how_you_speak = self._how_you_speak_block()
        if how_you_speak:
            sections.append(how_you_speak)

        # The User — anatomy line (always present) + nickname (33% roll).
        user_section = "## The User\n" + self._user_descriptor_line()
        nickname = self._nickname_line()
        if nickname:
            user_section += "\n" + nickname
        sections.append(user_section)

        # User Note — the user's own custom prompt injection (aiUserDescription,
        # global) plus any targeted injections (aiPromptInjections) that include
        # this trigger in their dests. Rendered by _user_note_block(dest).
        user_note_block = self._user_note_block(dest)
        if user_note_block:
            sections.append(user_note_block)

        # Session State — level, intensity tier, escalation directive,
        # Close!/Cumming! override, DENIAL/HYPNO level context.
        state_level = level if level is not None else self.state.corruption_level
        sections.append("## Session State\n" + self._session_state_block(state_level, popup_count=popup_count))

        # The Current Scene — active mood themes + the content instruction.
        # L61: scene block capped to top-SCENE_MOOD_CAP by intensity, with
        # focus_mood (the FV image's mood) always kept.
        mood_block = self._active_mood_themes(focus_mood)
        if mood_block:
            scene = "## The Current Scene\n" + mood_block
            content_instruction = self._mood_content_instruction()
            if content_instruction:
                scene += "\n" + content_instruction
            sections.append(scene)

        # RECENTLY SAID — rolling de-dup block (voice lines + captions). The
        # block carries its own subheading ("RECENTLY SAID — do NOT repeat...")
        # directly under the section header.
        recently_said = self._recently_said_block()
        if recently_said:
            sections.append("## RECENTLY SAID\n" + recently_said.strip("\n"))

        # The task text is ALWAYS last, after the separator.
        return "\n\n".join(sections) + "\n\n---\n\n" + task_text

    def _session_state_block(self, level: int, popup_count: int | None = None) -> str:
        """The '## Session State' block: current level, the tier escalation
        directive (one TIER_PROMPTS table), the Close!/Cumming! button override
        (which boosts the escalation tier + tells the model to react), and the
        denial/hypno level context. The escalation and button override live here
        centrally instead of being re-derived in each prompt builder."""
        max_level = getattr(self, "max_corruption_level", 12) or 12
        tier_num, special_context = self._get_tier(level)

        sex = self.settings.user_sex or "not_set"
        sex_key = sex if sex != "not_set" else "boy"

        # Close!/Cumming! button override — boosts the escalation tier.
        override_state = self.state.cum_override_state
        if override_state == "close":
            tier_num = 5
        elif override_state == "cumming":
            tier_num = 6

        # The tier escalation directive — one table, centrally.
        tier_prompt = self.experience_card.tier_line(sex_key, tier_num)

        lines = [f"Level: {level}/{max_level}"]
        if popup_count is not None:
            lines.append(f"Popups: {popup_count}")
        lines.append(tier_prompt)

        if override_state == "close":
            lines.append(
                f"User state: The user is AT THE EDGE right now, holding back (Level {level} of {max_level}). "
                f"Reference the level in your line: if it's early, tease how early it is to be this close already. "
                f"If it's late, tease how long they've taken to get here."
            )
        elif override_state == "cumming":
            lines.append(
                f"User state: The user is CUMMING right now (Level {level} of {max_level}). "
                f"Reference the level: if it's early, react to how early this is. "
                f"If it's late, react to how good it is to finally get here."
            )

        # L62: manual level-move context — set when a ◀/▶ move lands, cleared by
        # the next natural (XP) level-up. Same pattern as the override states
        # above: every destination sees it while it's live.
        move_ctx = getattr(self.state, "level_move_context", None)
        if move_ctx:
            if move_ctx.get("direction") == "back":
                lines.append(
                    f"User move context: The user moved BACK to this level manually "
                    f"(from level {move_ctx.get('from', '?')}) — they want to see it again, "
                    f"they can't get enough of it."
                )
            else:
                lines.append(
                    f"User move context: The user moved FORWARD to this level manually "
                    f"(from level {move_ctx.get('from', '?')}) — they skipped ahead on "
                    f"purpose and want to get on with it."
                )

        if special_context == "denial":
            lines.append(
                "Level context: This is a DENIAL level — every popup is blurred so the user can tell "
                "something is there but can't see it properly, and the captions are replaced with denial texts. "
                "The denial is in not being allowed to SEE, not just not being allowed to finish. "
                "Play to that frustration: they can feel it's there but can't get a clear look."
            )
        elif special_context == "hypno":
            lines.append(
                "Level context: This is a HYPNO level — a hypnotic spiral is overlaid on every popup, "
                "mesmerizing the user. The content is still visible underneath at reduced opacity, "
                "but the spiral is pulling their focus. They're getting hypnotized, can't look away, "
                "drooling while the spiral spins."
            )

        return "\n".join(lines)

    def _build_forced_view_prompt(self, level: int, mood_name: str = "", mood_theme: str = "") -> str:
        """Build the tier-aware forced view vision prompt.

        Identity, anatomy, nicknames, the tier escalation, and dedup all come
        from the centralized session prompt now. What stays here: the vision
        task (describe the image, then tell the user how to apply it to THEIR
        body), the per-image mood context (mood_name + mood_theme — which image
        it is, that's per-image state not per-session), and the first-person
        anchor. The returned prompt is the centralized prompt + this task."""
        # Per-image mood context — primes the vision model with what THIS mood is
        # about, and tells it to center its comment on that content (active
        # instruction, not just background, so the comment references the mood).
        mood_context = ""
        if mood_name:
            if mood_theme:
                mood_context = (
                    f"Context: This image is from the '{mood_name}' mood. "
                    f"The mood is themed: {mood_theme}\n"
                    f"Read the subject and anatomy in that mood's context.\n"
                    f"Your comment should center on what makes THIS mood's content turn the user on — "
                    f"reference the subject/style/content specifically, not just generic 'big breasts' praise.\n\n"
                )
            else:
                mood_context = (
                    f"Context: This image is from the '{mood_name}' mood. Read the subject and anatomy in that "
                    f"content's context. Center your comment on what you actually see in this image.\n\n"
                )

        task_text = self.experience_card.task(
            "forced_view", mood_context=mood_context
        )
        # level is NOT passed — this runs live, so Session State uses the
        # current corruption_level. (The level parameter stays for the tier
        # escalation context the old builder derived from it; the assembler
        # now owns the tier from live state.)
        return self.build_session_prompt(task_text, dest="forced_view", focus_mood=mood_name)

    def _build_burst_tts_prompt(self, phase: str) -> str:
        """Build a focused prompt for buttonless burst TTS line generation.

        phase: 'start' (burst begins) or 'end' (burst ends, popups close).
        The centralized session prompt owns identity, anatomy, scene, and
        dedup; only the phase instruction + JSON contract stay here."""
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

        task_text = self.experience_card.task(
            "burst", phase_instruction=phase_instruction
        )
        return self.build_session_prompt(task_text, dest="burst")
    
    def _generate_burst_tts(self, phase: str, fallback_line: str, on_queued=None, on_play: Any = None) -> None:
        """Make a lightweight text-only API call to generate a burst TTS line.
        
        phase: 'start' or 'end'.
        fallback_line: used if the API call fails or times out.
        on_play: Stage 2 — fired by the player when the line STARTS playing
        (the burst state change syncs with the voice).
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
                "max_tokens": TTS_LINE_MAX_TOKENS,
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
                parsed = self._parse_json_content(content)
                line = parsed.get("text", fallback_line)
                # Stage 2: burst lines jump the queue and fire on_play at playback
                self._enqueue_tts(line, tag=f"burst_{phase}", priority=True, on_play=on_play)
                logging.info(f"Burst {phase} TTS: {line}")
                if on_queued:
                    on_queued()
        except Exception as e:
            logging.debug(f"Burst TTS API failed ({phase}): {e}")
            # Stage 2: the fallback line gets the same jump + callback
            self._enqueue_tts(fallback_line, tag=f"burst_{phase}", priority=True, on_play=on_play)
            if on_queued:
                on_queued()
    
    def _generate_spam_tts(self) -> None:
        """Make a lightweight text-only API call to generate a spam-close TTS tease.

        The centralized session prompt owns identity, anatomy, scene, and
        dedup; only the spam-close tease task + JSON contract stay here."""
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model

        task_text = self.experience_card.task("spam_close")
        prompt = self.build_session_prompt(task_text, dest="spam_close")

        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "Generate a teasing line:"},
        ]

        fallback = "Stop closing them so fast, you'll miss the good stuff~"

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
                "max_tokens": TTS_LINE_MAX_TOKENS,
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
                parsed = self._parse_json_content(content)
                line = parsed.get("text", fallback)
                self._enqueue_tts(line)
                logging.info(f"Spam close TTS: {line}")
        except Exception as e:
            logging.debug(f"Spam TTS API failed: {e}")
            self._enqueue_tts(fallback)
    
    def _build_forced_tts_prompt(self) -> str:
        """Build a focused prompt for forced TTS line generation.

        The centralized session prompt owns identity, anatomy, the tier
        escalation, the Close!/Cumming! state, and dedup. What stays here:
        the trigger framing (a periodic forced voice line while the user is
        going) and the JSON contract. Routes with level=None (live state)."""
        task_text = self.experience_card.task("forced_tts")
        return self.build_session_prompt(task_text, dest="forced_tts")

    def _parse_json_content(self, content: str, text_key: str = "text") -> dict:
        """Parse a model JSON payload leniently (always returns a dict).

        Absorbs the shape slips that make naive json.loads + .get crash:
        fenced code blocks, double-encoded objects (a quoted JSON object
        decodes to a str), and bare strings. Non-JSON content that is not
        empty is treated as the raw line (the model answered but dropped
        the wrapper); only an empty payload raises json.JSONDecodeError,
        so callers' failure paths still trigger on truly broken calls.
        """
        for marker in ("```json", "```JSON", "```"):
            content = content.replace(marker, "")
        content = content.strip()
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            # Shape slip: the model answered but dropped the JSON wrapper.
            # A truncated JSON object (max_tokens cut it mid-line) is the
            # usual cause of the raw-fragment symptom — recover the partial
            # line instead of reading the JSON wrapper aloud.
            recovered = _recover_json_text(content, text_key)
            if recovered is not None:
                data = {text_key: recovered}
            elif content:
                data = {text_key: content}
            else:
                raise
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except json.JSONDecodeError:
                data = {text_key: data}
        if not isinstance(data, dict):
            data = {text_key: str(data)}
        return data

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
                "max_tokens": TTS_LINE_MAX_TOKENS,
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
            parsed = self._parse_json_content(content)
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

    def _announce_level_up(self, level: int) -> None:
        """Pack mode: announce a level-up via the prompt-based level-up TTS
        (same pattern as the other TTS triggers — the line is generated by the
        AI in character, never hardcoded). The vanilla trigger advanced the
        level; we just narrate it."""
        if not self.settings.ai_tts_enabled:
            return
        Thread(target=self._generate_level_up_tts, args=(level,), daemon=True).start()

    # ---- Vision helpers ----

    def _generate_level_up_tts(self, level: int) -> None:
        """AI-generated level-up TTS — routed through the centralized session
        prompt (same pattern as forced TTS). The level is explicit in the
        task (this fires on the level-up moment); Session State itself uses
        live state, matching the other live triggers."""
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model

        max_level = getattr(self, "max_corruption_level", 12) or 12

        task_text = self.experience_card.task(
            "level_up", level=level, max_level=max_level
        )
        prompt = self.build_session_prompt(task_text, dest="level_up")

        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "Generate a level-up tease:"},
        ]

        try:
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": 0.7,
                "max_tokens": TTS_LINE_MAX_TOKENS,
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
            parsed = self._parse_json_content(content)
            line = parsed.get("text", "").strip()

            if line:
                logging.info(f"Level-up TTS (AI): '{line}'")
                self._enqueue_tts(line, tag="level", priority=True)
            else:
                logging.warning("Level-up TTS: empty response, using fallback")
                self._enqueue_tts(f"Level {level}~ The intensity is rising~", tag="level", priority=True)

        except Exception as e:
            logging.warning(f"Level-up TTS failed: {e}, using fallback")
            self._enqueue_tts(f"Level {level}~ The intensity is rising~", tag="level", priority=True)

    # ---- Vision helpers ----

    @staticmethod
    def _sniff_image_mime(data: bytes) -> str:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return "image/png"
        if data[:2] == b"\xff\xd8":
            return "image/jpeg"
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return "image/gif"
        return "image/png"

    def _encode_image(self, image_path: str | Path) -> tuple[str, str] | None:
        """Encode an image file as base64, returning (base64, mime).
        Cap on: longest side 1600px + q80 JPEG. Cap off: raw bytes, MIME sniffed."""
        try:
            data = Path(image_path).read_bytes()
        except (OSError, IOError) as e:
            logging.warning(f"Failed to read image {image_path}: {e}")
            return None
        if getattr(self.settings, "ai_vision_cap", 0):
            from PIL import Image
            import io
            img = Image.open(io.BytesIO(data))
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            max_size = 1600
            if max(img.size) > max_size:
                ratio = max_size / max(img.size)
                img = img.resize((int(img.size[0] * ratio), int(img.size[1] * ratio)), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            return base64.b64encode(buf.getvalue()).decode("utf-8"), "image/jpeg"
        return base64.b64encode(data).decode("utf-8"), self._sniff_image_mime(data)
            # ---- Screen awareness (async, every N turns) ----

    def _query_vision(self, image_path: str | Path, prompt: str) -> dict | None:
        """Send an image + prompt to the vision model and return parsed JSON."""
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model

        # Encode image
        enc = self._encode_image(image_path)
        if not enc:
            return None
        b64_img, mime = enc

        # Build vision message
        messages = [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Analyze this image:"},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64_img}"}},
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
            return self._parse_json_content(content)

        except (urllib.error.URLError, json.JSONDecodeError, KeyError, IndexError, TimeoutError, OSError) as e:
            logging.warning(f"Vision query failed: {e}")
            return None

    def _query_vision_text(self, prompt: str) -> dict | None:
        """Send a text-only prompt to the model and return parsed JSON.

        Same endpoint/model/auth as _query_vision but no image — used for
        mood theme synthesis (mood name + collected tags/descriptions in,
        a single theme sentence out).
        """
        api_url = self.settings.ai_api_url
        api_key = self.settings.ai_api_key
        model = self.settings.ai_model

        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "Return the JSON object:"},
        ]

        try:
            data = json.dumps({
                "model": model,
                "messages": messages,
                "temperature": 0.4,
                "max_tokens": 200,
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
            return self._parse_json_content(content)

        except (urllib.error.URLError, json.JSONDecodeError, KeyError, IndexError, TimeoutError, OSError) as e:
            logging.warning(f"Vision text query failed: {e}")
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

            # Media richness -> intensity nudge (bucketed, capped at MEDIA_BONUS_MAX).
# The aiVisionMediaImpact toggle disables the WHOLE bonus so the AI's
# content classification alone drives mood ordering. Hypnos are global
# overlays, not per-mood content — excluded from scoring.
            media_impact = bool(getattr(self.settings, "ai_vision_media_impact", 1))
            media_bonus = _media_bonus(caption_count, video_count, audio_count, media_impact)

            # Determine mood type for floor generation
            has_images = bool(mood_images)
            has_videos = bool(video_count)
            is_audio_only = not has_images and not has_videos

            if has_images:
                # Vision analysis on RANDOM sample images (uniform random subset,
                # not the first N — a mood's first files can be thematically
                # clustered, which skewed themes toward one-off details like
                # "white-haired girls"). The theme synthesis generalizes across
                # whatever random slice lands here.
                sample_names = (
                    random.sample(mood_images, samples)
                    if len(mood_images) > samples
                    else list(mood_images)
                )
                sample_paths = []
                for img_name in sample_names:
                    img_path = self.pack.paths.image / img_name
                    if img_path.exists():
                        sample_paths.append(str(img_path))

                intensities = []
                descriptions = []
                focuses = []
                tags = []
                pre_prompt = VISION_PRE_ANALYSIS_PROMPT.format(mood_name=mood_name, bands=INTENSITY_BANDS)
                for img_path in sample_paths:
                    result = self._query_vision(img_path, pre_prompt)
                    if result:
                        intensities.append(result.get("intensity", 3))
                        descriptions.append(result.get("description", ""))
                        focus = str(result.get("sexual_focus", "")).strip()
                        if focus:
                            focuses.append(focus)
                        tags.extend(result.get("tags", []))

                avg_intensity = max(intensities) if intensities else 3
                description = " | ".join(descriptions) if descriptions else "Unknown"
                mood_tags = list(set(tags))[:8]

                # Mood theme synthesis — one text-only call per image-mood,
                # gated on the aiVisionMoodThemes toggle. Produces a reusable
                # sentence describing what the mood is about (subject + style
                # + sexual focus) for TTS/caption/forced-view prompts.
                theme = ""
                if getattr(self.settings, "ai_vision_mood_themes", 1) and (mood_tags or descriptions):
                    theme_result = self._query_vision_text(
                        VISION_MOOD_THEME_PROMPT.format(
                            mood_name=mood_name,
                            bands=INTENSITY_BANDS,
                            tags=", ".join(mood_tags) if mood_tags else "(none)",
                            descriptions=" | ".join(descriptions) if descriptions else "(none)",
                            focuses=" | ".join(focuses) if focuses else "(none)",
                        )
                    )
                    if theme_result and theme_result.get("theme", "").strip():
                        theme = theme_result["theme"].strip()
                        logging.info(f"Mood theme '{mood_name}': {theme}")
                        # Mood-level rating from the synthesis (text-only, sees the
                        # combined tags/descriptions). Prefer it over the per-image
                        # ceiling; keep the ceiling if it returns no number.
                        theme_intensity = theme_result.get("intensity")
                        if isinstance(theme_intensity, int) and not isinstance(theme_intensity, bool):
                            avg_intensity = max(1, min(AI_INTENSITY_MAX, theme_intensity))

                final_intensity = max(
                    1, min(AI_INTENSITY_MAX + MEDIA_BONUS_MAX, avg_intensity + media_bonus)
                )
            elif has_videos:
                # Video-only mood: no vision, but videos are inherently more intense
                avg_intensity = 9  # Baseline for video-only (nudity-level on the 1-20 scale)
                description = "Video content"
                mood_tags = []
                theme = ""
                # Video-only baseline 9: motion implies action, so assume a nude-level mood.
                final_intensity = max(
                    1, min(AI_INTENSITY_MAX + MEDIA_BONUS_MAX, avg_intensity + media_bonus)
                )
            else:
                # Audio-only mood: lower baseline, no visual content
                avg_intensity = 5  # Lower baseline for audio-only (suggestive-level on the 1-20 scale)
                description = "Audio content"
                mood_tags = []
                theme = ""
                # Audio-only baseline 5: no visual content to rate — default to suggestive-level.
                final_intensity = max(
                    1, min(AI_INTENSITY_MAX + MEDIA_BONUS_MAX, avg_intensity + media_bonus)
                )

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
                "theme": theme,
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





    # ---- Forced View: AI picks image, analyzes it, spawns oversized popup + TTS ----

    def _run_forced_view(self, root: Any) -> None:
        """Pick a random image, analyze it, spawn an oversized popup, and speak about it."""
        # Stage 1: pending TTS lines are NO LONGER dropped here. The old
        # _tts_queue.clear() wiped any line the producer hadn't finished yet,
        # which is why forced-TTS / level-up lines vanished before forced views.
        # Instead, later (before playing) we _wait_tts_drained() so those lines
        # land first and the forced view plays in sync with its own popup.

        # Wait for any in-flight synthesis/playback to finish before we commit
        for _ in range(50):  # max ~5s wait
            if not self._tts_inflight:
                break
            time.sleep(0.1)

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

        # Vision analysis for teasing comment — tier-aware prompt, primed with
        # the image's mood name + theme so the model reads anatomy in context
        mood_name, mood_theme = self._image_mood_theme(img_name)
        prompt = self._build_forced_view_prompt(self.state.corruption_level, mood_name, mood_theme)
        self._turn_step("fv vision start")
        result = self._query_vision(str(img_path), prompt)
        self._turn_step("fv vision done")
        comment = "Look at this~ Isn't it beautiful~"
        if result and result.get("comment"):
            comment = result["comment"]

        # Speak the tease — generate MP3 first so popup syncs with audio start
        if self.settings.ai_tts_enabled:
            # Stage 2: route the forced view through the SAME unified engine chain
            # (pocket-tts → audio.cpp → edge-tts, each T3-bounded) that the synth
            # producer uses — one engine chain in the file instead of two copies.
            # _synthesize returns a path on success or None on failure (its own
            # per-engine try/excepts make a wedged engine non-fatal).
            self._turn_step("fv tts synth start")
            tmp_path = self._synthesize(comment)
            self._turn_step("fv tts synth done")
            if not tmp_path:
                logging.warning("Forced view TTS generation failed (unified _synthesize returned None)")


        def _spawn_popup() -> None:
            """Runs on the main Tk thread (scheduled via root.after).

            Tk widget creation on the worker thread blacked out the popup on
            Windows (geometry applied, image surface never painted). Regular
            popups build on the main thread via RollTarget — mirror that."""
            try:
                from features.forced_view_popup import ForcedViewPopup
                ForcedViewPopup(root, self.settings, self.pack, self.state, img_path, comment,
                                on_close=self._clear_forced_view_hold)
                # Spam hold window opens: while the forced view image is on
                # screen, spam closes earn no XP / moving / tease / bursts.
                self._forced_view_active = time.time()
                logging.info(f"AI forced view: {img_name}, comment: {comment[:50]}")
            except Exception as e:
                logging.warning(f"Failed to spawn forced view popup: {e}")

        # Play the TTS and spawn the popup in sync. The playback lock IS the
        # sync gate: while we hold it, the player is flag-paused
        # (_forced_view_playing) and nothing else can be emitting, so the voice
        # starts immediately after we schedule the popup — the popup can never
        # lead the voice, even if the queue was warm (the old drain wait raced
        # the in-flight line; the lock waits for it deterministically).
        if self.settings.ai_tts_enabled and tmp_path:
            import os
            self._turn_step("fv audio gate start")
            self._forced_view_playing = True
            try:
                with self._tts_playback_lock:
                    # Holding it = the in-flight line is done; voice starts now.
                    root.after(0, _spawn_popup)
                    self._turn_step("fv play start")
                    self._play_tts_file(tmp_path)
                    self._turn_step("fv play done")
            finally:
                self._forced_view_playing = False
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        else:
            # TTS disabled or synthesis failed: no audio to sync to — show now.
            root.after(0, _spawn_popup)

    def _clear_forced_view_hold(self) -> None:
        """Fired (Tk thread) when a forced-view popup fades and closes: the
        spam hold window ends, AND the min-interval clock starts — the next
        forced view can't fire until `aiForcedViewMinInterval` seconds AFTER
        this despawn (L59: was spawn-referenced, which the popup outlived,
        so the gate passed before it ever meant anything)."""
        self._forced_view_active = 0.0
        self._last_forced_view_time = time.time()

    def _turn_step(self, label: str) -> None:
        """Timestamp a stage within the current turn thread.

        Lets a wedged turn be read straight off the log: the LAST step logged
        before the log goes silent is the call that stalled. Each line carries
        the turn id (correlate interleaved turns) and seconds since turn start.
        """
        elapsed = time.time() - self._turn_start
        self._last_step = label
        logging.info(f"TURN[{self._turn_id}] {label} (+{elapsed:.1f}s)")

    def _turn_watchdog(self) -> None:
        """Separate thread: fire if the turn outlives its budget.

        Runs on its OWN thread because the turn thread is exactly the one that
        may be wedged (e.g. stuck inside _run_forced_view's pocket-tts synth /
        mpv playback / vision call). If the turn thread were alive it would be
        doing work; a turn still marked active past the budget means it is stuck
        somewhere — so we log the last named step reached (the wedge location).
        aiTurnWatchdogMs = 0 disables the watchdog.
        """
        budget_ms = int(getattr(self.settings, "ai_turn_watchdog_ms", 120000) or 0)
        if budget_ms <= 0:
            return
        try:
            time.sleep(budget_ms / 1000.0)
        except Exception:
            return
        if self._turn_active:
            total = time.time() - self._turn_start
            logging.warning(
                f"TURN[{self._turn_id}] STILL RUNNING after {total:.1f}s "
                f"(watchdog={budget_ms}ms) — last step: {self._last_step}"
            )

    def _run_bounded(self, fn, *args, timeout: float = 90.0, what: str = "TTS synth") -> tuple:
        """Run fn(*args) in a daemon thread; join for at most `timeout` seconds.

        Returns (completed, value): (True, fn's result) if it finished in time
        (value is the result, or an Exception if it raised), else (False, None)
        — a wedged call (a pocket-tts inference that never returns, or an
        edge-tts websocket that stalls mid-stream) becomes a bounded skip instead
        of a multi-minute freeze of the turn thread. The call keeps running in
        the background (daemon, GC'd with the process) but no longer holds us.
        """
        box = {}

        def _runner():
            try:
                box["r"] = fn(*args)
            except Exception as e:
                box["r"] = e  # surface as failure, don't lose the error

        th = Thread(target=_runner, daemon=True)
        th.start()
        th.join(timeout)
        if th.is_alive():
            logging.warning(f"{what} TIMEOUT after {timeout:.0f}s — skipping (the call keeps running detached)")
            return (False, None)
        return (True, box.get("r"))

    def run_turn(self, root) -> None:
        """Run one turn tick (background thread): bursts, spam closes, XP,
        corruption advance, forced TTS/view triggers. (The old per-turn
        AI query/action pipeline was removed with the centralized prompts.)"""

        # Trigger vision analysis
    # ---- Screen awareness config removed ----

        # Check if another AI turn is already running
        if not self._ai_turn_lock.acquire(blocking=False):
            return

        Thread(target=self._run_turn_thread, args=(root,), daemon=True).start()

    def _run_turn_thread(self, root) -> None:
        try:
            # ── Turn-thread stall diagnostics: stamp start + launch watchdog ──
            # The watchdog runs on its own thread (the turn thread is exactly
            # the one that may wedge) and reports the last named step if we
            # overrun the aiTurnWatchdogMs budget.
            self._turn_id += 1
            self._turn_start = time.time()
            self._last_step = "turn start"
            self._turn_active = True
            Thread(target=self._turn_watchdog, daemon=True).start()
            self._turn_step("turn start")

            # Update burst timers (decrement, end expired bursts)
            self._update_bursts()
            self._turn_step("bursts done")


            # Pack mode: announce level-ups via a prompt-based TTS line (the
            # vanilla trigger advanced the level, so we detect the change here)
            if self.pack_mode:
                current = self.state.corruption_level
                if current > self._last_announced_level:
                    self._last_announced_level = current
                    # L60: drop pre-flush lines (they name the old level/moods)
                    # BEFORE the level-up line + level caption are enqueued, so
                    # those two carry the new epoch and the stale ones are gone.
                    self._flush_tts_stale(f"pack level up to {current}")
                    self._announce_level_up(current)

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
            # Spam hold: while a forced-view popup is on screen, spam closes
            # earn nothing — no XP, no moving popups, no TTS tease, no bursts.
            # The user is staring at the picture; the spam reaction resumes
            # when the popup fades (on_close clears _forced_view_active).
            if len(recent) >= 5 and not self._forced_view_active:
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
                    self.settings.moving_chance = min(self.settings.ai_corruption_moving_spam_cap, max(5, floor["movingChance"]))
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
                            logging.info(f"Buttonless burst auto-triggered! ({burst_chance}% chance, {burst_turns} turns)")
                            # Stage 2: the burst line JUMPS the TTS queue (priority)
                            # and the buttonless state applies WHEN the "buttons are
                            # gone" line plays (on_play) — voice and buttons sync,
                            # and the turn thread never blocks on generation.
                            self._active_bursts["buttonless"] = burst_turns  # timer starts now
                            self._burst_counts[current_level] = current_count + 1
                            self._burst_cooldown = 10  # 10 turn cooldown before next burst
                            def on_burst_start_play():
                                self.settings.buttonless = True
                                self.settings.clickthrough_enabled = True
                                self.settings.timeout_enabled = True
                                logging.info("Buttonless burst START (buttons disabled at playback)")
                            if self.settings.ai_tts_enabled:
                                Thread(target=self._generate_burst_tts,
                                       args=("start", "Now the buttons are gone~"),
                                       kwargs={"on_play": on_burst_start_play},
                                       daemon=True).start()
                            else:
                                # TTS off: state applies at event time (old behavior)
                                on_burst_start_play()
                            self.settings.moving_chance = min(self.settings.ai_corruption_moving_spam_cap, max(5, floor["movingChance"]))

            # Forced View: auto-trigger based on frequency setting + time cap
            self._turn_step("forced_view check")
            if self._forced_view_active:
                # Popup still on screen: "turns until next forced view"
                # freezes. L57 let turns keep ticking under the popup, so
                # without this guard the counter would re-reach frequency
                # while the image was still up and the min-interval gate
                # (spawn-referenced, outlived by the popup) would pass --
                # back-to-back forced views. Counter resumes at its
                # frozen value once the popup despawns.
                pass
            else:
                self._forced_view_turns_since_last += 1
                if self.settings.ai_forced_view_enabled and self._forced_view_turns_since_last >= self.settings.ai_forced_view_frequency:
                    # Time-based cap: don't fire if not enough seconds have
                    # passed since the last forced view DEspawned (L59: was
                    # spawn-referenced; the popup outlives the interval).
                    fv_min_interval = self.settings.ai_forced_view_min_interval or 20
                    if time.time() - self._last_forced_view_time >= fv_min_interval:
                        self._forced_view_turns_since_last = 0
                        self._turn_step("fv spawn")
                        # FV on its own worker thread: it blocks for vision +
                        # synthesis + (behind the playback lock) the in-flight
                        # line, so it must not occupy the turn thread -- while
                        # it runs, spam-close XP, time XP and level-up
                        # announces keep ticking on subsequent turns.
                        Thread(target=self._run_forced_view, args=(root,), daemon=True).start()
                        logging.info(f"AI forced view auto-triggered (every {self.settings.ai_forced_view_frequency} turns)")
                else:
                    # Reset moving speech flag when not spam-closing
                    self._moving_speaking = False

            if self.behavior.is_leaving_be:
                self.add_xp(XP_LEAVE_BE_BONUS, "leave-be")
            # Idle = seconds since the user's last popup close (30s grace before
            # anything counts). Recomputed each turn rather than accumulated, so
            # the value always reflects reality and re-arms cleanly after a bonus.
            self.behavior.idle_seconds = max(0, int(time.time() - self.behavior.last_active) - 30)
            if self.behavior.idle_seconds >= 60:
                self.add_xp(XP_IDLE_BONUS, "idle")
                self.behavior.last_active = time.time()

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
                    # L69: moods arriving while the level has moved on since the
                    # mood set was applied are the level's pool landing, not a
                    # spontaneous decision — say so. Same-level drift is genuine
                    # curation.
                    if self.state.corruption_level == self._moods_applied_for_level:
                        logging.info(f"AI mood change: {removed} → {added}, active: {current_moods}")
                    else:
                        logging.info(f"Level {self.state.corruption_level} mood pool applied: {removed} → {added}, active: {current_moods}")
                self._previous_moods = current_moods
        finally:
            self._turn_step("turn done")
            self._turn_active = False
            self._last_step = "idle"
            self._ai_turn_lock.release()

    def set_last_displayed_image(self, image_name: str) -> None:
        """Set the last displayed image for vision analysis."""
        self._last_displayed_image = image_name
