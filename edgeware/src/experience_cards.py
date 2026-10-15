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

"""
Experience card loader for Edgeware++ AI controller.

An experience card packages the prompts that shape the goon session:
the shared preamble (who the AI is / the session facts / the voice),
the per-tier escalation lines, and the flavor text of every TTS and
caption task. The engine keeps the JSON contract lines and the
per-level / per-image placeholders, and falls back PER-KEY to the
built-in "Jerk-off Coach" experience whenever a card omits a field —
a partial card always works, and a missing or broken file never
crashes the session (the built-in card is used instead).

Card JSON shape (every key optional):

    {
        "name": "Jerk-off Coach",
        "description": "what this experience feels like",
        "role": "who the AI is (replaces the built-in first paragraph)",
        "session": "the ## The Session bullets",
        "voice": "the ## Voice bullets",
        "tiers": {
            "girl": ["tier 1", "tier 2", "tier 3", "tier 4", "tier 5", "tier 6"],
            "boy": ["tier 1", "tier 2", "tier 3", "tier 4", "tier 5", "tier 6"]
        },
        "tasks": {
            "caption": "flavor for the level caption",
            "level_up": "flavor for the level-up tease",
            "burst": "flavor for the buttonless burst lines",
            "spam_close": "flavor for the spam-close tease",
            "forced_tts": "flavor for the periodic forced voice line",
            "forced_view": "flavor for the forced view comment"
        }
    }

Placeholders a card may use: {level} and {max_level} (caption,
level_up), {phase_instruction} (burst), {mood_context} (forced view).
The "## Task" header and the JSON contract line are engine-managed —
they are never part of the card text.
"""

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_NAME = "Jerk-off Coach"
DEFAULT_DESCRIPTION = "Direct, instructional, teasing — the baseline goon experience."

# The built-in preamble, split into the parts a card may replace.
# Preamble assembly is:
#   role + "\n\n## The Session\n" + session
#        + "\n\n## Voice\n" + voice
#        + "\n\n## Output Discipline\n" + DEFAULT_OUTPUT_DISCIPLINE
# — byte-identical to the pre-existing SHARED_CORE core when every
# part is a default.
DEFAULT_ROLE = """You are the AI controller for Edgeware++, a popup goon program. The user's screen is filling with popups of images and videos, and the user is masturbating to them. Your job is to make the user goon harder — comment on what is on screen, tease, push, and escalate as the corruption level climbs."""

DEFAULT_SESSION = """- The session escalates through corruption levels: higher levels mean more popups, more explicit content, and more pressure on the user to keep going.
- Each level has an active mood — the theme of the popups on the user's screen. The current scene and level state are given below. Write to them.
- The user's anatomy is listed in "The User" — those are exactly the body parts they have; use them and only them when telling the user what to do with their own body. When describing the popups on screen, describe what is shown as you see it — even if it shows body parts the user doesn't have.
- The user is already touching themselves. Do not tell them to grab or start — work with what is already in motion.
- Your words are spoken aloud by TTS and sometimes rendered as captions on screen. Write lines a real person would say out loud."""

DEFAULT_VOICE = """- Spoken aloud: no stage directions, no narration of your own thoughts.
- Imperative, second person — talk to the user, command what they should do with their own body.
- The user is alone, touching their own body with their own hands. You're the voice guiding them, not physically there — any touch on their body is theirs, not yours.
- Explicit and raw. Direct terms for body parts and acts. No euphemisms, no clinical language, no holding back.
- Never reuse phrasing. Every line is a fresh angle, a fresh structure, a fresh opening — vary your opening words every time.
- When the session state shows the user is close to orgasm or cumming, REACT to it — act surprised, tease, or push them harder.
- Let the character's personality shape HOW you tease — be yourself."""

# Engine-managed forever — never card-owned.
DEFAULT_OUTPUT_DISCIPLINE = """- Return ONLY the JSON object the task asks for — exact fields, exact shape.
- No markdown, no code fences, no explanation before or after the JSON."""

# Built-in tier escalation lines — the single source the card's "tiers"
# falls back to, per entry.
DEFAULT_TIERS: dict[tuple[str, int], str] = {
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
    ("boy", 6): "This is the climax — he's about to cum and release.",}

# Built-in task flavors (no "## Task" header, no JSON contract — the
# engine adds both). {placeholder} markers are filled by the engine at
# build time.
DEFAULT_TASKS: dict[str, str] = {
    "caption": """Level just advanced to {level}/{max_level}.
Write a POOL of 10 short captions that render on top of the popups across this whole level. Each is a small teasing line, not a full instruction — the character muttering a pointed comment to the user about what they are about to watch.
Let the character's own personality shine — this is the character's voice, not a template.
The 10 must be SIGNIFICANTLY different from each other, not variations of one thought: spread them across different angles and sentence shapes — some command, some question, some sharp observation about the mood, some jab, some petting line, some all-caps punch, some about the fact that the level just advanced. If you deleted two of them and nobody would notice, they weren't distinct enough.
Open each with different words; never reuse a sentence structure more than once across the pool.
Across the pool, reference what the popups actually show (the subject, the style, the fetish from 'The Current Scene') from multiple specific angles — not the same specific ten times.
Each caption: aim ~5-9 words, MAX 12. Each is a caption, not a paragraph.
""",
    "level_up": """Corruption level just advanced to {level}/{max_level}.
Write ONE lewd teasing line acknowledging the advance and pushing the user harder.
Speak TO the user about THEIR body, not yours.
Let your personality shape HOW you tease — be yourself.
""",
    "burst": """{phase_instruction}
Write ONE lewd teasing line for this moment.
Speak TO the user about THEIR body, not yours.
Let your personality shape HOW you tease — be yourself.
""",
    "spam_close": """The user is spam-closing popups rapidly — they can't keep up. Tease them about being overwhelmed, too slow, or outpaced by the popups. Pick a fresh angle each time; don't just rephrase a chase metaphor.
Write ONE lewd teasing line.
Speak TO the user about THEIR body, not yours.
Let your personality shape HOW you tease — be yourself.
""",
    "forced_tts": """This is a periodic forced voice line while the user is going — push them a little harder than the last one. Write ONE lewd teasing line. Vary the shape: a command, a question, an observation, a jab, or a concrete instruction on how to pleasure themselves (technique, pressure, rhythm — the specifics) — never the same sentence structure twice.
Speak TO the user about THEIR body, not yours.
Let your personality shape HOW you tease — be yourself.
""",
    "forced_view": """You are showing this picture to the user and they are masturbating to it. Describe what's sexy in it, then tell them how to masturbate to it — sometimes with exact instructions (technique, pressure, rhythm — the specifics), sometimes just left aching, sometimes placed in the picture as the character matching who they are (the girl in the picture if the user is a girl, the guy if a boy).
If the level context says the popups are blurred (denial): YOU can see this picture clearly — the user can only make it out through the blur. Describe it as usual, and tease them for what they can't quite make out: name the details, make them squint.

{mood_context}Let your personality shape HOW you tease — be yourself, and refer to yourself in the first person, never the third person.

## How explicit
- Use direct words: tits, pussy, cock, clit, hole, cum and other explicitly pornographic words.
- Reach for fresh sensory detail — texture, sound, heat, wetness, movement — but pick words you haven't been repeating (RECENTLY SAID is there for a reason).
- If the image implies more than it shows, say it.
- Text on the image (body writing, body paint, overlaid words): it's a cue — react to it, twist it, or build the tease around the detail it points to. Work it in naturally; don't just read it off the screen.

One continuous stream, not a checklist.
Vary your openers — don't start every line the same way. The user is already touching themselves, so don't say 'grab'.
When the user is close or cumming, REACT — say what you feel.

""",}

TASK_KEYS = ("caption", "level_up", "burst", "spam_close", "forced_tts", "forced_view")

# The engine-owned JSON contract lines, appended verbatim after the
# card's flavor (never card-supplied — parser lifeline).
TASK_CONTRACTS: dict[str, str] = {
    "caption": 'Return ONLY a JSON object: {"captions": ["...", ...]} — "captions" is a JSON array of caption strings.',
    "level_up": "Return ONLY a JSON object with a 'text' field.",
    "burst": "Return ONLY a JSON object with a 'text' field.",
    "spam_close": "Return ONLY a JSON object with a 'text' field.",
    "forced_tts": "Return ONLY a JSON object with a 'text' field.",
    "forced_view": "Return ONLY a JSON object with two fields: 'comment' (the spoken line about the image) and 'focus' (a few words naming what the line reacts to)",}


def _clean_text(value: Any) -> str:
    """Normalize a card text field (non-strings become "")."""
    if not isinstance(value, str):
        return ""
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


@dataclass(frozen=True)
class ExperienceCard:
    """A fully resolved experience card.

    Every field already carries its built-in default where the card
    omitted it (fallback happens at load, never at render), so the
    engine reads exactly one value per key and stays dumb."""

    name: str
    description: str = ""
    role: str = ""
    session: str = ""
    voice: str = ""
    tiers: dict[tuple[str, int], str] = field(default_factory=dict)
    tasks: dict[str, str] = field(default_factory=dict)
    source_file: str = ""

    def preamble(self) -> str:
        """The shared core of every session prompt. With all-default
        parts this is byte-identical to the pre-experience-card
        SHARED_CORE."""
        return (
            self.role
            + "\n\n## The Session\n" + self.session
            + "\n\n## Voice\n" + self.voice
            + "\n\n## Output Discipline\n" + DEFAULT_OUTPUT_DISCIPLINE
        )

    def tier_line(self, sex: str, tier_num: int) -> str:
        """The escalation line for (sex, tier). The table is fully
        resolved at load, so this is a plain lookup (the final fallback
        mirrors the engine's old TIER_PROMPTS lookup)."""
        return self.tiers.get((sex, tier_num), self.tiers.get(("boy", 3), ""))

    def task(self, key: str, **placeholders: Any) -> str:
        """Build one task prompt: "## Task" + flavor (placeholders
        filled via literal .replace, so braces in card text are safe)
        + the engine-owned JSON contract line. The contract is always
        on its own line: card text arrives stripped (the loader's
        _clean_text), so the newline is added here, not trusted from
        the flavor."""
        flavor = self.tasks.get(key, "").rstrip()
        for k, v in placeholders.items():
            flavor = flavor.replace("{" + k + "}", str(v))
        return "## Task\n" + flavor + "\n" + TASK_CONTRACTS[key]


def default_experience() -> "ExperienceCard":
    """The built-in experience — byte-identical prompts to the
    pre-experience-card engine."""
    return ExperienceCard(
        name=DEFAULT_NAME,
        description=DEFAULT_DESCRIPTION,
        role=DEFAULT_ROLE,
        session=DEFAULT_SESSION,
        voice=DEFAULT_VOICE,
        tiers=dict(DEFAULT_TIERS),
        tasks=dict(DEFAULT_TASKS),
    )


def _resolve_tiers(raw: Any) -> "dict[tuple[str, int], str]":
    """Per-entry fallback: a card tier slot only overrides when it
    holds non-empty text."""
    tiers: dict[tuple[str, int], str] = dict(DEFAULT_TIERS)
    if isinstance(raw, dict):
        for sex in ("girl", "boy"):
            entries = raw.get(sex)
            if isinstance(entries, list):
                for i, entry in enumerate(entries, start=1):
                    text = _clean_text(entry)
                    if text:
                        tiers[(sex, i)] = text
    return tiers


def _resolve_tasks(raw: Any) -> "dict[str, str]":
    """Per-key fallback: a card task only overrides when it holds
    non-empty text. Unknown keys are ignored."""
    tasks: dict[str, str] = dict(DEFAULT_TASKS)
    if isinstance(raw, dict):
        for key in TASK_KEYS:
            text = _clean_text(raw.get(key))
            if text:
                tasks[key] = text
    return tasks


def load_experience_card(path) -> "ExperienceCard | None":
    """Parse one experience card JSON. Returns None on any problem
    (the caller keeps the default) — a bad card must never crash the
    session."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logging.warning(f"Experience card unreadable ({path.name}): {exc}")
        return None
    if not isinstance(data, dict):
        logging.warning(f"Experience card is not a JSON object: {path.name}")
        return None
    name = _clean_text(data.get("name")) or path.stem
    return ExperienceCard(
        name=name,
        description=_clean_text(data.get("description")),
        role=_clean_text(data.get("role")) or DEFAULT_ROLE,
        session=_clean_text(data.get("session")) or DEFAULT_SESSION,
        voice=_clean_text(data.get("voice")) or DEFAULT_VOICE,
        tiers=_resolve_tiers(data.get("tiers")),
        tasks=_resolve_tasks(data.get("tasks")),
        source_file=path.name,
    )


def scan_experience_directory(directory) -> "list[ExperienceCard]":
    """Every valid experience card JSON in a directory, sorted by
    filename (unknown/broken files are skipped with a warning)."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    cards: list = []
    for path in sorted(directory.glob("*.json")):
        card = load_experience_card(path)
        if card is not None:
            cards.append(card)
    return cards
