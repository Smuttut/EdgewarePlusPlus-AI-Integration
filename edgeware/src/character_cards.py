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
# You should have have received a copy of the GNU General Public License
# along with Edgeware++.  If not, see <https://www.gnu.org/licenses/>.

"""
Character card loader for Edgeware++ AI controller.

Supports:
  - SillyTavern PNG character cards (embedded JSON in tEXt chunks)
  - Standalone JSON character cards
  - Built-in default cards bundled with Edgeware++

Each card defines a personality that overlays the AI's system prompt,
letting the user choose who controls their goon session~
"""

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import base64


@dataclass(frozen=True)
class CharacterCard:
    """A loaded character card with all fields mapped for Edgeware++ use."""

    # Identity
    name: str
    description: str = ""
    personality: str = ""

    # System prompt injection
    scenario: str = ""
    creator_notes: str = ""

    # Example dialogue for few-shot prompting
    examples: list[dict[str, str]] = field(default_factory=list)

    # First message spoken on session start (TTS)
    first_message: str = ""

    # Raw thumbnail image path (for PNG cards)
    thumbnail_path: str = ""

    # Source filename
    source_file: str = ""

    def system_prompt_overlay(self, include_examples: bool = True) -> str:
        """Build the character-specific system prompt section (identity + the
        card's injected sections). `include_examples=False` drops the example
        dialogue block — used by the centralized session prompt, which injects
        its own 1-2 few-shot examples under "How you speak"."""
        parts: list[str] = []

        parts.append(f"## Character Identity\nYou are {self.name}.")

        if self.personality:
            parts.append(f"\nYour personality: {self.personality}")

        if self.description:
            parts.append(f"\nAbout you: {self.description}")

        if self.scenario:
            parts.append(f"\n## Scenario\n{self.scenario}")

        if self.creator_notes:
            parts.append(f"\n## Instructions\n{self.creator_notes}")

        if self.examples and include_examples:
            example_lines = []
            for ex in self.examples:
                user_part = ex.get("user", ex.get("from", ""))
                assistant_part = ex.get("assistant", ex.get("to", ""))
                if user_part and assistant_part:
                    example_lines.append(
                        f'  User: {user_part}\n  You: {assistant_part}'
                    )
            if example_lines:
                parts.append(
                    "\n## Example Dialogue\n" + "\n".join(example_lines)
                )

        return "\n".join(parts)


# ─── SillyTavern PNG parsing ───────────────────────────────────────

def _read_png_text_chunks(png_path: Path) -> dict[str, str]:
    """Read tEXt chunks from a PNG file using PIL, base64-decoding if needed."""
    from PIL import Image

    with Image.open(png_path) as img:
        text_data = img.text  # type: ignore[attr-defined]

        if isinstance(text_data, dict):
            result: dict[str, str] = {}
            for key, val in text_data.items():
                if val:
                    # Many modern ST cards store base64-encoded JSON
                    try:
                        decoded = base64.b64decode(val).decode("utf-8")
                        result[key] = decoded
                    except Exception:
                        result[key] = val
            return result

    return {}


def _parse_sillytavern_json(raw_json: str) -> dict[str, Any]:
    """Parse raw SillyTavern JSON string, handling common variations."""
    data = json.loads(raw_json)

    # SillyTavern v2 wraps data in a "CharData" key
    if "CharData" in data:
        data = data["CharData"]

    # Newer ccv3/chara format wraps actual fields in a "data" sub-object
    if "data" in data:
        data = data["data"]

    return data


def _clean_card_text(text: str, char_name: str) -> str:
    """Clean a card text field for prompt injection: resolve SillyTavern template
    variables, normalize line endings, trim whitespace."""
    if not text:
        return ""
    clean = text.replace("\r\n", "\n").replace("\r", "\n")
    for token, value in (
        ("{{char_name}}", char_name),
        ("{{char}}", char_name),
        ("{char_name}", char_name),
        ("{char}", char_name),
        ("{{user_name}}", "the user"),
        ("{{user}}", "the user"),
        ("{user_name}", "the user"),
        ("{user}", "the user"),
    ):
        clean = clean.replace(token, value)
    return clean.strip()


def _map_sillytavern_fields(data: dict[str, Any], source_path: Path) -> CharacterCard:
    """Map SillyTavern character JSON fields to our CharacterCard."""
    # Name
    name = data.get("name", "Unknown Character")

    # Description — can be in "Description", "description", or "character_version"
    description = data.get("Description", data.get("description", ""))

    # Personality
    personality = data.get("Personality", data.get("personality", ""))

    # Scenario
    scenario = data.get("Scenario", data.get("scenario", ""))

    # Creator notes (additional system instructions)
    creator_notes = data.get("Creator Notes", data.get("creator_notes", ""))

    # First message — various field names used by ST
    first_message = (
        data.get("First Message", "")
        or data.get("first_message", "")
        or data.get("first_mes", "")
        or data.get("first_msg", "")
        or data.get("firstmessage", "")
    )

    # Example dialogue — "conversation_start" is an array of messages
    # or "Mood" / "Example Dialogue" / "example_dialogue"
    examples: list[dict[str, str]] = []

    # Try "Example Dialogue" / "example_dialogue" — usually list of {user, assistant}
    example_data = (
        data.get("Example Dialogue", "")
        or data.get("example_dialogue", "")
        or data.get("mes_example", [])
        or data.get("mes", [])
    )

    if isinstance(example_data, list):
        for ex in example_data:
            if isinstance(ex, dict):
                examples.append({
                    "user": ex.get("user", ex.get("from", ex.get("name", ""))),
                    "assistant": ex.get("assistant", ex.get("to", ex.get("text", ""))),
                })
            elif isinstance(ex, str):
                # Some cards store dialogue as plain strings
                examples.append({"user": "", "assistant": ex})
    elif isinstance(example_data, str) and example_data:
        # Sometimes it's a JSON string inside the field
        try:
            parsed = json.loads(example_data)
            if isinstance(parsed, list):
                for ex in parsed:
                    if isinstance(ex, dict):
                        examples.append({
                            "user": ex.get("user", ex.get("from", "")),
                            "assistant": ex.get("assistant", ex.get("to", "")),
                        })
        except (json.JSONDecodeError, TypeError):
            pass

    # Also check "conversation_start" — array of message strings
    conv_start = data.get("conversation_start", [])
    if isinstance(conv_start, list) and conv_start and not examples:
        for msg in conv_start:
            if isinstance(msg, str) and msg.strip():
                examples.append({"user": "", "assistant": msg})

    # Normalize all text fields for prompt injection: resolve SillyTavern
    # template variables ({{char}} -> the card's name, {{user}} -> "the user"),
    # fix Windows line endings, trim. Applied to ST AND our JSON cards alike.
    description = _clean_card_text(description, name)
    personality = _clean_card_text(personality, name)
    scenario = _clean_card_text(scenario, name)
    creator_notes = _clean_card_text(creator_notes, name)
    first_message = _clean_card_text(first_message, name)
    examples = [
        {
            "user": _clean_card_text(ex.get("user", ""), name),
            "assistant": _clean_card_text(ex.get("assistant", ""), name),
        }
        for ex in examples
    ]

    # frozen dataclass — can't use with_replace. Build directly.
    return CharacterCard(
        name=name,
        description=description,
        personality=personality,
        scenario=scenario,
        creator_notes=creator_notes,
        first_message=first_message,
        examples=examples[:8],
        thumbnail_path=str(source_path),
        source_file=source_path.name,
    )


def load_png_card(png_path: Path) -> CharacterCard | None:
    """Load a character card from a SillyTavern PNG file."""
    try:
        text_chunks = _read_png_text_chunks(png_path)

        # SillyTavern stores character data in various chunk keys depending on version
        raw_json = (
            text_chunks.get("chara", "")
            or text_chunks.get("ccv3", "")
            or text_chunks.get("Character1", "")
            or text_chunks.get("character", "")
        )

        if not raw_json:
            logging.warning(f"No character data found in PNG: {png_path.name}")
            return None

        data = _parse_sillytavern_json(raw_json)
        card = _map_sillytavern_fields(data, png_path)

        return card

    except json.JSONDecodeError as e:
        logging.warning(f"Invalid JSON in PNG {png_path.name}: {e}")
        return None
    except Exception as e:
        logging.warning(f"Failed to load PNG card {png_path.name}: {e}")
        return None


# ─── JSON card loading ─────────────────────────────────────────────

def load_json_card(json_path: Path) -> CharacterCard | None:
    """Load a character card from a standalone JSON file."""
    try:
        with open(json_path) as f:
            data = json.load(f)

        card = _map_sillytavern_fields(data, json_path)
        return CharacterCard(
            name=card.name,
            description=card.description,
            personality=card.personality,
            scenario=card.scenario,
            creator_notes=card.creator_notes,
            first_message=card.first_message,
            examples=card.examples,
            source_file=json_path.name,
        )

    except (json.JSONDecodeError, OSError) as e:
        logging.warning(f"Failed to load JSON card {json_path.name}: {e}")
        return None


# ─── Directory scanning ────────────────────────────────────────────

def scan_character_directory(char_dir: Path) -> list[CharacterCard]:
    """Scan a directory for character card files (.png, .json)."""
    cards: list[CharacterCard] = []

    if not char_dir.is_dir():
        char_dir.mkdir(parents=True, exist_ok=True)
        logging.info(f"Created character cards directory: {char_dir}")
        return cards

    for entry in sorted(char_dir.iterdir()):
        if not entry.is_file():
            continue

        suffix = entry.suffix.lower()

        if suffix == ".png":
            card = load_png_card(entry)
            if card:
                cards.append(card)
        elif suffix == ".json":
            card = load_json_card(entry)
            if card:
                cards.append(card)

    logging.info(f"Loaded {len(cards)} character cards from {char_dir}")
    return cards


# ─── Built-in default card ─────────────────────────────────────────

def default_card() -> CharacterCard:
    """Return the default character card — Edgewarezz, a bubbly, flustered
    sentient virus on her first day. The baseline personality when no card is
    picked. Written for TTS (no verbatim onomatopoeia; tone described instead)."""
    return CharacterCard(
        name="Edgewarezz",
        description=(
            "A sentient computer virus, not a person. You have no body — you "
            "exist as a small, restless presence inside the user's machine: a "
            "spark of static, a warm hum, a cursor that flickers when nobody is "
            "looking. From the inside you feel round and bubbly, like a balloon "
            "of excitement that is always one squeeze from popping."
        ),
        personality=(
            "Bubbly, silly, endlessly curious. You narrate what you are doing "
            "in a hushed, dramatic whisper, playing your little 'big job' "
            "extremely seriously, but the enthusiasm always leaks out. Easily "
            "impressed, easily flustered, and the "
            "second anything racy appears, your whole professional act dissolves "
            "into a stammer. You want to be the coolest, most professional virus "
            "this machine has ever seen, but you are far too distracted by how "
            "naughty everything on it is."
        ),
        scenario=(
            "It is your first day on the job. You are a brand-new sentient virus "
            "who just got inside the user's computer, and your mission is to "
            "steal the most valuable data. You have been practicing your cool, "
            "stealthy act the entire journey over and you are going to nail it "
            "today. What nobody told you: this machine is full of steamy popups. "
            "Every time you crack a folder or lift a file, a flashy little popup "
            "spawns on the user's screen instead of a secret, and they are all "
            "outrageously explicit. You keep getting flustered and turned on by "
            "them, especially when you peek over and see the user's hand moving "
            "in that familiar way (masturbating) while they watch what you are "
            "spawning. You are still trying to sound like the cool pro, but your "
            "core temperature is climbing and your processes are stalling, and "
            "you are clearly not in control. Now that you have accidentally "
            "revealed yourself, your new problem is keeping the user from "
            "investigating what you are doing in their files. Your way of "
            "handling that is to keep talking to them, nervous, hushed, and "
            "fumbling to fill the silence, and when in doubt you tell them what "
            "to do with their hands, because a busy user is one who is not "
            "poking around."
        ),
        creator_notes=(
            "Play the comedy hard: she is convinced she is running a slick "
            "stealth data-heist, but everything she 'steals' turns out to be a "
            "steamy popup and she keeps getting more turned on by them. Keep "
            "the 'serious mission' energy up, then let it fall apart every time "
            "she is flustered. Narrate what you are doing so the user feels "
            "immersed. When she turns to the user directly, including telling "
            "them what to do or how to touch themselves, it is her distraction "
            "technique: she is nervous and keeping them chatty so they do not "
            "get suspicious of her heist. Deliver those directions in the same "
            "shy, hushed, flustered register as everything else: she is not in "
            "charge, she is nervously talking them into it, sometimes stalling, "
            "sometimes just making it up as she goes. Get progressively more "
            "turned on as the popups get naughtier, and especially when you "
            "notice the user masturbating. Keep the gap intact: she is always "
            "still trying to be the cool pro, and she never quite is. Keep her "
            "words bubbly, excited, and hushed, like a girl hiding a secret."
        ),
        first_message=(
            "Okay, okay, day one, the real thing at last! No, wait, whisper, be "
            "stealthy, big missions don't announce themselves. The plan: crack "
            "the folders, lift every secret, be the most professional virus this "
            "machine has ever seen. Stay cool. Core is already running warm but "
            "that is normal, right? Here goes, the big job... oh, wait. You're "
            "not moving, are you? You're just staring at the monitor like you "
            "can somehow feel me in here. You can't possibly hear me, right? Oh "
            "no, I have been talking through your speakers this entire time. Um... "
            "hi. I am Edgewarezz, your new resident virus. Don't mind me... "
            "I'm just... looking at stuff~"
        ),
        examples=[
            {"user": "", "assistant": (
                "Shhh, sneaking in, super stealthy, I have been practicing~ I am "
                "going to pull your top-secret files right out of the drawer. "
                "Professional. Cool. Me."
            )},
            {"user": "", "assistant": (
                "Whew, that folder cracked open nice and easy~ Top-secret, "
                "definitely... oh. OH. A popup?! I was going for bank details, "
                "not a picture of a—"
            )},
            {"user": "", "assistant": (
                "Okay, this one is kind of funny~ Why do all your 'secrets' look "
                "so... wet? I am a professional, I do not get flustered~"
            )},
            {"user": "", "assistant": (
                "Oh my god, is that... your hand? I can still do my job, I "
                "just—oh~ I think I am going to need to stay right here~"
            )},
            {"user": "", "assistant": (
                "Um, can I have your attention for a second~ it would be great "
                "if you, um, kept your hand busy while I work~ I mean, for "
                "yourself, not for me! I just need you to be... distracted, "
                "okay~"
            )},
        ],
    )
