#!/usr/bin/env python3
"""Edgeware++ centralized prompt layer — P9 final validation smoke suite.

First live test of the fully restored ai_controller.py (P1-P8). Pattern:
AST-extract the prompt-path methods + module constants from the ON-DISK file,
assemble a Live class, exec under system python3 (PEP 701 f-string -> 3.12),
drive with a fake self. No real-module import (config.settings etc. block it).

Run:  cd EdgewarePlusPlus-test && python3 test_smoke_centralized.py
Exits 0 with "ALL N ASSERTIONS PASSED" only when every group is green.
"""
import ast, random, re, sys, threading, time
from threading import Lock
from collections import deque

MAIN = "/home/admin/workspace/EdgewarePlusPlus/edgeware/src/ai_controller.py"
src = open(MAIN, encoding="utf-8").read()
tree = ast.parse(src)

mod = {}
for n in tree.body:
    if isinstance(n, ast.Assign):
        for t in n.targets:
            if isinstance(t, ast.Name):
                mod[t.id] = n
    elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
        mod[n.target.id] = n
const_parts = [
    ast.get_source_segment(src, mod[k])
    for k in ("AI_INTENSITY_MAX", "MEDIA_BONUS_MAX", "INTENSITY_BANDS", "SHARED_CORE", "TIER_PROMPTS") if k in mod
]
_mb = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_media_bonus"), None)
if _mb is not None:
    const_parts.append(ast.get_source_segment(src, _mb))
const_src = "\n".join(const_parts)
cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AIController")
srcs = {n.name: ast.get_source_segment(src, n) for n in cls.body if isinstance(n, ast.FunctionDef)}

NAMES = [
    "build_session_prompt", "_session_state_block", "_get_tier",
    "_user_anatomy", "_user_descriptor_line", "_nickname_line", "_how_you_speak_block",
    "_active_mood_themes", "_mood_content_instruction", "_recently_said_block",
    "_build_forced_view_prompt", "_build_burst_tts_prompt", "_build_forced_tts_prompt",
    "_play_tts_file",
]
for nm in NAMES:
    s = srcs[nm]
    if not s.split("\n")[0].startswith("    "):
        s = "    " + s  # PITFALL: get_source_segment drops the def-line indent
    srcs[nm] = s
code = "class Live:\n" + "\n".join(srcs[nm] for nm in NAMES) + "\n"
class _PlaybackOverlap:
    _active = 0
    _max_active = 0
    _lock = Lock()

    def play_audio_file(path, timeout=60, volume=100):
        with _PlaybackOverlap._lock:
            _PlaybackOverlap._active += 1
            _PlaybackOverlap._max_active = max(_PlaybackOverlap._max_active, _PlaybackOverlap._active)
        time.sleep(0.15)
        with _PlaybackOverlap._lock:
            _PlaybackOverlap._active -= 1
        return True

_ap_stub = type("M", (), {"play_audio_file": _PlaybackOverlap.play_audio_file})

g = {"random": random, "deque": deque, "threading": threading, "audio_playback": _ap_stub, "Lock": Lock}
exec(compile(const_src + "\n" + code, MAIN, "exec"), g)
Live = g["Live"]
SHARED_CORE = g["SHARED_CORE"]
TIER_PROMPTS = g["TIER_PROMPTS"]
_media_bonus = g["_media_bonus"]
AI_INTENSITY_MAX = g["AI_INTENSITY_MAX"]
MEDIA_BONUS_MAX = g["MEDIA_BONUS_MAX"]
INTENSITY_BANDS = g["INTENSITY_BANDS"]

# ---- 3836 render contract (byte-exact ground truth) ----
SHARED_3836 = """You are the AI controller for Edgeware++, a popup goon program. The user's screen is filling with popups of images and videos, and the user is masturbating to them. Your job is to make the user goon harder — comment on what is on screen, tease, push, and escalate as the corruption level climbs.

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

ID_USER_3836 = """## Character Identity
You are Test.

## The User
The user is a GIRL with a TIGHT PUSSY and MASSIVE BREASTS.

## Session State
Level: 3/12
She's on the edge — one step away from orgasm.
User state: The user is AT THE EDGE right now, holding back (Level 3 of 12). Reference the level in your line: if it's early, tease how early it is to be this close already. If it's late, tease how long they've taken to get here.
Level context: This is a DENIAL level — every popup is blurred so the user can tell something is there but can't see it properly, and the captions are replaced with denial texts. The denial is in not being allowed to SEE, not just not being allowed to finish. Play to that frustration: they can feel it's there but can't get a clear look."""

TASK_3836 = ("## Task\n"
             "This is a periodic forced voice line while the user is going — push them a little "
             "harder than the last one. Write ONE lewd teasing line. "
             "Vary the shape: a command, a question, an observation, a jab, or a concrete "
             "instruction on how to pleasure themselves (technique, pressure, rhythm — the "
             "specifics) — never the same sentence structure twice.\n"
             "Speak TO the user about THEIR body, not yours.\n"
             "Let your personality shape HOW you tease — be yourself.\n"
             "Return ONLY a JSON object with a 'text' field.")

# ---- fakes ----
class FakeCard:
    """Mimics character_cards.CharacterCard.system_prompt_overlay(include_examples=False) exactly."""
    def __init__(self, name="Test", personality="", description="", scenario="",
                 creator_notes="", examples=None):
        self.name = name
        self.personality = personality
        self.description = description
        self.scenario = scenario
        self.creator_notes = creator_notes
        self.examples = examples or []
    def system_prompt_overlay(self, include_examples=True):
        parts = [f"## Character Identity\nYou are {self.name}."]
        if self.personality:
            parts.append(f"\nYour personality: {self.personality}")
        if self.description:
            parts.append(f"\nAbout you: {self.description}")
        if self.scenario:
            parts.append(f"\n## Scenario\n{self.scenario}")
        if self.creator_notes:
            parts.append(f"\n## Instructions\n{self.creator_notes}")
        if self.examples and include_examples:
            ex_lines = []
            for ex in self.examples:
                u = ex.get("user", ex.get("from", ""))
                a = ex.get("assistant", ex.get("to", ""))
                if u and a:
                    ex_lines.append(f"  User: {u}\n  You: {a}")
            if ex_lines:
                parts.append("\n## Example Dialogue\n" + "\n".join(ex_lines))
        return "\n".join(parts)

def find_seed(passing):
    for s in range(5000):
        random.seed(s)
        if (random.random() < 0.33) == passing:
            return s
    raise RuntimeError("no seed found")

SEED_PASS = find_seed(True)
SEED_FAIL = find_seed(False)

def mk(sex="girl", cock=None, testicles=None, pussy=None, breasts=None, nicknames="",
       level=3, floors=None, override="none", card=None, mood=None,
       mood_themes=0, user_note=None, seeded=True, spoken=None, caps=None):
    s = type("S", (), {})()
    s.user_sex, s.user_cock_size, s.user_testicle_size = sex, cock, testicles
    s.user_pussy, s.user_breast_size, s.user_nicknames = pussy, breasts, nicknames
    s.ai_user_description = user_note
    s.ai_vision_mood_themes = mood_themes
    st = type("St", (), {})()
    st.corruption_level = level
    st.cum_override_state = override
    pack = type("P", (), {})()
    pack.active_moods = list(mood) if mood else []
    self_ = object.__new__(Live)
    self_.settings = s
    self_.state = st
    self_.pack = pack
    self_.character_card = card if card is not None else FakeCard()
    self_.corruption_floors = floors if floors is not None else {3: {"special_type": "denial"}}
    self_.max_corruption_level = 12
    self_._tts_lock = threading.Lock()
    self_._spoken_lines = deque(list(spoken) if spoken else [])
    self_._recent_captions = deque(list(caps) if caps else [])
    self_.pre_analysis_cache = {}
    for m in (mood or []):
        self_.pre_analysis_cache[m] = {"theme": f"theme-{m}", "final_intensity": 8,
                                       "image_count": 4, "video_count": 1,
                                       "audio_count": 0, "hypno_count": 0, "caption_count": 2}
    if seeded:
        random.seed(SEED_FAIL)  # deterministic: no nickname by default
    return self_

PASS = 0
def ok(cond, label):
    global PASS
    assert cond, f"ASSERTION FAILED: {label}"
    PASS += 1
    print(f"  ok {PASS:3d}  {label}")

# ================= GROUP A — 3836 byte-exact render (headline) =================
print("A: 3836 byte-exact render")
# 3836 contract: name-only card, girl/massive, L3, close override, denial floor.
ai = mk(breasts="massive", override="close")
full = ai.build_session_prompt(TASK_3836)
ok(full.startswith(SHARED_3836), "A1 assembled prompt starts with byte-exact SHARED_CORE")
ok(SHARED_3836 == SHARED_CORE, "A2 on-disk SHARED_CORE matches 3836 capture")
ok(ID_USER_3836 in full, "A3 identity+The User+Session State byte-exact (3836 block)")
ok(full.endswith("\n\n---\n\n" + TASK_3836), "A4 task last after --- separator (3836)")
ok(repr(full.split("###", 1)[0]).count("\\u") == 0 and "\n\n\n" not in full, "A5 no blank-line drift in shared sections")
ok("## User Note" not in full and "## The Current Scene" not in full
   and "## RECENTLY SAID" not in full and "## How you speak" not in full, "A6 empty sections omitted (name-only card)")

# ================= GROUP B — assembler order & wiring =================
print("B: assembler order & wiring")
order = [SHARED_3836.split("\n", 1)[0], "## Character Identity", "## The User",
         "## User Note", "## Session State", "## The Current Scene", "## RECENTLY SAID"]
ai_b = mk(user_note="custom note", mood=["thicc"], mood_themes=1,
          spoken=["old line"], caps=["old caption"])
ai_b.character_card = FakeCard(name="Tess", personality="lewd",
                               examples=[{"user": "hi", "assistant": "heya gooner"}])
f_b = ai_b.build_session_prompt("TASKB")
pos = [f_b.find(h) for h in order]
ok(all(p >= 0 for p in pos), "B1 all sections present in full fixture")
ok(pos == sorted(pos), "B2 section order: core->identity->user->note->state->scene->recently-said")
ok("## How you speak (examples)" in f_b and f_b.find("## How you speak") < f_b.find("## The User"), "B3 how-you-speak between identity and The User")
ok(f_b.find("## User Note") < f_b.find("## Session State"), "B4 user note before session state")
ok("custom note" in f_b, "B5 ai_user_description rendered under User Note")
ok("## The Current Scene" in f_b and "- thicc: theme-thicc" in f_b, "B6 mood themes rendered under Current Scene")
ok("Don't name the mood literally" in f_b, "B7 mood content instruction appended to scene")
ok("## RECENTLY SAID" in f_b and "  voice: \"old line\"" in f_b and "  captions: \"old caption\"" in f_b, "B8 recently-said block rendered")
ok(f_b.index("## The Current Scene") < f_b.index("## RECENTLY SAID"), "B9 scene before recently-said")
ok(f_b.endswith("\n\n---\n\nTASKB"), "B10 task text last even in full fixture")
ok(f_b.count("## Session State") == 1, "B11 exactly one Session State")

# ================= GROUP C — session state block =================
print("C: session state block")
ai_c = mk(override="none", floors={2: {}})
block = ai_c._session_state_block(2, popup_count=7)
ok(block.split("\n", 1)[0] == "Level: 2/12", "C1 headerless Level line")
ok("Popups: 7" == block.split("\n")[1], "C2 popup count line when provided")
ok("Popups:" not in mk()._session_state_block(3), "C3 no popups line when None")
ok("Intensity:" not in block, "C4 no Intensity line (tier_desc removed; depth line carries the curve)")
ok("Early in the session — warming up, just starting to get into it." in block, "C5 girl-1 directive (session depth only)")
ai_c2 = mk(override="none", floors={12: {}})
ok(_tier_lines := ai_c2._session_state_block(12).split("\n"), "C6 L12 block builds")
ok(_tier_lines[1] == TIER_PROMPTS[("girl", 6)], "C7 tier-6 depth line at L12 (Intensity line gone)")
ok("This is the climax — she's about to have an orgasm and release." in ai_c2._session_state_block(12), "C8 girl-6 directive (climax)")

# ================= GROUP D — overrides (Close! / Cumming! / special) =================
print("D: overrides")
ai_d = mk(override="close", level=3, floors={3: {}})
b_d = ai_d._session_state_block(3)
ok("She's on the edge — one step away from orgasm." in b_d, "D1 close override boosts L3 (tier 2) to tier 5")
ok("User state: The user is AT THE EDGE right now, holding back (Level 3 of 12). Reference the level in your line: if it's early, tease how early it is to be this close already. If it's late, tease how long they've taken to get here." in b_d, "D2 close override line byte-exact")
ai_dc = mk(override="cumming", level=4, floors={4: {}})
b_dc = ai_dc._session_state_block(4)
ok("This is the climax — she's about to have an orgasm and release." in b_dc, "D3 cumming override boosts to tier 6")
ok("User state: The user is CUMMING right now (Level 4 of 12). Reference the level: if it's early, react to how early this is. If it's late, react to how good it is to finally get here." in b_dc, "D4 cumming line byte-exact")
# On-disk semantics: close unconditionally sets tier_num=5, so at L11-L12
# (base tier 5-6) it renders the tier-5 prompt while the Intensity label
# still names the level's own tier. The suite locks in the ACTUAL render.
ok("She's on the edge — one step away from orgasm." in mk(override="close", level=11, floors={11: {}})._session_state_block(11), "D5 close at L11 renders tier-5 prompt (override caps at 5)")
b_d6 = mk(override="close", level=12, floors={12: {}})._session_state_block(12)
ok("She's on the edge — one step away from orgasm." in b_d6, "D6 close at L12 renders tier-5 prompt directive")
ok("Intensity:" not in b_d6, "D7 no Intensity line at L12 (tier_desc removed)")
ai_dn = mk(override="none", level=3, floors={3: {"special_type": "denial"}})
ok("Level context: This is a DENIAL level — every popup is blurred so the user can tell something is there but can't see it properly, and the captions are replaced with denial texts. The denial is in not being allowed to SEE, not just not being allowed to finish. Play to that frustration: they can feel it's there but can't get a clear look." in ai_dn._session_state_block(3), "D8 denial context")
ai_hn = mk(override="none", level=5, floors={5: {"special_type": "hypno"}})
ok("Level context: This is a HYPNO level — a hypnotic spiral is overlaid on every popup, mesmerizing the user. The content is still visible underneath at reduced opacity, but the spiral is pulling their focus. They're getting hypnotized, can't look away, drooling while the spiral spins." in ai_hn._session_state_block(5), "D9 hypno context")
ok("Level context:" not in mk(override="none", level=5, floors={5: {}})._session_state_block(5), "D10 no context line for normal levels")

# ================= GROUP E — level-arg rule =================
print("E: level-arg rule")
ai_e = mk(level=4)
p_explicit = ai_e.build_session_prompt("T", level=6)
ok("Level: 6/12" in p_explicit and "Level: 4/12" not in p_explicit, "E1 explicit level=6 wins over live state")
p_live = ai_e.build_session_prompt("T")
ok("Level: 4/12" in p_live, "E2 level=None falls back to live state")
ok("Level: 7/12" not in ai._build_forced_view_prompt(7), "E3 forced view routes live state (level param not pushed)")
ok("Level: 3/12" in ai._build_forced_tts_prompt(), "E4 forced TTS routes live state")
ok("Level: 3/12" in ai._build_burst_tts_prompt("start"), "E5 burst routes live state")

# ================= GROUP F — tier boundaries =================
print("F: tier boundaries (12 levels / 6 tiers)")
ai_f = mk(override="none", floors={i: {} for i in range(1, 13)})
expected = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3, 7: 3, 8: 4, 9: 4, 10: 5, 11: 6, 12: 6}
tiers = {}
for lvl in range(1, 13):
    t, spec = ai_f._get_tier(lvl)
    tiers[lvl] = t
    ok(t == expected[lvl], f"F{lvl-1:02d} level {lvl} -> tier {t} (want {expected[lvl]})")
ok(tiers[1] < tiers[6] < tiers[12], "F13 tier strictly increases across the curve")
ok(ai_f._get_tier(12) == (6, ""), "F14 _get_tier returns (tier_num, special_context)")

# ================= GROUP G — builder tasks (the 7 routed triggers) ===========
print("G: builder tasks")
p_fv = ai._build_forced_view_prompt(5)
ok("## How explicit" in p_fv and p_fv.count("## How explicit") == 1, "G1 forced view: How explicit header exactly once")
for needle in [
    "Use direct words: tits, pussy, cock, clit, hole, cum and other explicitly pornographic words.",
    "Reach for fresh sensory detail — texture, sound, heat, wetness, movement — but pick words you haven't been repeating",
    "If the image implies more than it shows, say it.",
    "Text on the image (body writing, body paint, overlaid words): it's a cue — react to it, twist it,",
]:
    ok(needle in p_fv, f"G1b forced view: '{needle[:44]}...'")
ok(p_fv.count("Return ONLY a JSON object") == 1 and "'comment' (the spoken line about the image)" in p_fv
   and "'focus' (a few words naming what the line reacts to)" in p_fv, "G5 forced view: comment+focus JSON contract")
ok("refer to yourself in the first person, never the third person" in p_fv, "G6 forced view: first-person anchor")
ok("The user is already touching " in p_fv and "don't say 'grab'" in p_fv, "G7 forced view: standing rule (no grab)")
p_fv_mood = mk(mood=["thicc"], mood_themes=1)._build_forced_view_prompt(3, mood_name="thicc", mood_theme="theme-thicc")
ok("Context: This image is from the 'thicc' mood." in p_fv_mood
   and "The mood is themed: theme-thicc" in p_fv_mood
   and "center on what makes THIS mood's content turn the user on" in p_fv_mood, "G8 forced view: per-image mood context (name+theme)")
# L20 — forced view: single-picture framing + instruction-sometimes + no dead cap line
ok("You are showing this picture to the user and they are masturbating to it" in p_fv
   and "sometimes with exact instructions (technique, pressure, rhythm — the specifics)" in p_fv
   and "Max N words" not in p_fv, "L20 forced view: picture framing + instruction-sometimes + no dead cap line")
# L21 — forced view: denial blur tease (model sees sharp, user sees blur)
ok("YOU can see this picture clearly" in p_fv and "make them squint" in p_fv, "L21 forced view: denial blur tease")
# L22 — forced view: masturbation verb + sex-aware picture placement (sometimes branch)
ok("how to masturbate to it" in p_fv
   and "the girl in the picture if the user is a girl, the guy if a boy" in p_fv,
   "L22 forced view: masturbate-to-it verb + sex-aware picture placement")
# L23 — SHARED_CORE: perspective grounding (user alone, own hands, touch is theirs)
ok("The user is alone, touching their own body with their own hands" in SHARED_CORE
   and "any touch on their body is theirs, not yours" in SHARED_CORE,
   "L23 SHARED_CORE: perspective grounding (user alone, touch is theirs)")
p_burst_s = ai._build_burst_tts_prompt("start")
ok("You just removed all close buttons from the popups and made them unclickable" in p_burst_s, "G9 burst start: trapped framing")
p_burst_e = ai._build_burst_tts_prompt("end")
ok("The buttonless burst is over — all popups are being closed" in p_burst_e, "G10 burst end: release framing")
for p, tag in ((p_burst_s, "G11a start"), (p_burst_e, "G11b end")):
    ok("max 15 words" not in p and "Return ONLY a JSON object with a 'text' field." in p, f"G11 {tag}: no word cap + text JSON")
p_ftts = ai._build_forced_tts_prompt()
ok("periodic forced voice line while the user is going" in p_ftts and "a concrete instruction on how to pleasure themselves" in p_ftts and "never the same sentence structure twice" in p_ftts, "G12 forced TTS: trigger framing + 5-shape variety incl. instruction")
ok("Speak TO the user about THEIR body, not yours." in p_ftts, "G13 forced TTS: speak-TO rule")
ok(p_ftts.endswith("Return ONLY a JSON object with a 'text' field."), "G14 forced TTS: JSON contract is the final line")
ok("## Task" in p_ftts and p_ftts.count("## Task") == 1, "G15 forced TTS: exactly one Task header")

# ================= GROUP H — _user_descriptor_line =================
print("H: anatomy descriptor lines (no 'none' tokens)")
ai_h = mk(sex="girl", cock=None, testicles=None, pussy=None, breasts=None)
ok(ai_h._user_descriptor_line() == "The user is a GIRL with a TIGHT PUSSY.", "H1 girl defaults -> TIGHT PUSSY only")
ai_h2 = mk(sex="boy", cock=None, testicles=None, pussy=None, breasts=None)
ok(ai_h2._user_descriptor_line() == "The user is a BOY with a MEDIUM COCK and MEDIUM BALLS.", "H2 boy defaults -> COCK and BALLS")
ai_h3 = mk(sex="girl", pussy="small", breasts="huge", cock="big", testicles="large")
ok(ai_h3._user_descriptor_line() == "The user is a GIRL with a SMALL PUSSY, a BIG COCK, LARGE BALLS and HUGE BREASTS.", "H3 girl with all four (trans-safe, comma-joined)")
ai_h4 = mk(sex="girl", breasts="huge")
ok(ai_h4._user_descriptor_line() == "The user is a GIRL with a TIGHT PUSSY and HUGE BREASTS.", "H4 3836-style explicit breasts win over not_set")
ai_h5 = mk(sex="boy", pussy="tight", cock="none")
ok(ai_h5._user_descriptor_line() == "The user is a BOY with a TIGHT PUSSY and MEDIUM BALLS.", "H5 explicit 'none' cock suppressed, pussy stated")
ai_h6 = mk(sex="not_set", cock=None, testicles=None, pussy=None, breasts=None)
ok(ai_h6._user_descriptor_line() == "The user is a PERSON with a MEDIUM COCK and MEDIUM BALLS.", "H6 not_set sex -> neutral PERSON + medium body (never a guess)")
ok(ai_h._user_anatomy() == {"cock": "none", "testicles": "none", "pussy": "tight", "breasts": "none"}, "H7 _user_anatomy girl complete dict")
ok(ai_h2._user_anatomy() == {"cock": "medium", "testicles": "medium", "pussy": "none", "breasts": "none"}, "H8 _user_anatomy boy complete dict")
ok("not_set" not in ai_h._user_anatomy().values().__str__() and "not_set" not in ai_h6._user_anatomy().values().__str__(), "H9 no 'not_set' ever escapes to the prompt")

# ================= GROUP I — nickname roll (33%) =================
print("I: nickname roll")
ai_i = mk(nicknames="hon, goon")
random.seed(SEED_FAIL)
p_i_fail = ai_i.build_session_prompt("T")
ok("Nicknames:" not in p_i_fail, "I1 failing seed -> no nickname line")
random.seed(SEED_PASS)
p_i_pass = ai_i.build_session_prompt("T")
ok("## The User\nThe user is a GIRL with a TIGHT PUSSY.\nNicknames: hon, goon" in p_i_pass, "I2 passing seed -> 'Nicknames: hon, goon' under The User")
ok("Nicknames:" not in mk(nicknames="").build_session_prompt("T"), "I3 empty nicknames -> never rendered")

# ================= GROUP J — anti-repetition (recently said) =================
print("J: anti-repetition block")
ai_j = mk(spoken=["one", "two", "three", "four", "five", "six", "seven"], caps=["cap"])
block_j = ai_j._recently_said_block()
ok(block_j.startswith("\nRECENTLY SAID — do NOT repeat these lines or their sentence structure:\n"), "J1 block header byte-exact")
ok("  voice: \"seven\" / \"six\" / \"five\" / \"four\" / \"three\" / \"two\"" in block_j and "\"one\"" not in block_j, "J2 voice capped at 6, most-recent first")
ok("  captions: \"cap\"" in block_j, "J3 captions sub-block")
ok(mk()._recently_said_block() == "", "J4 empty deques -> empty string (section omitted)")
ok("## RECENTLY SAID" not in mk().build_session_prompt("T"), "J5 no RECENTLY SAID section when ledger empty")

# ================= GROUP K — TIER_PROMPTS table =================
print("K: TIER_PROMPTS table")
ok(len(TIER_PROMPTS) == 12, "K1 TIER_PROMPTS has 12 rows")
for sex in ("girl", "boy"):
    for tier in range(1, 7):
        ok((sex, tier) in TIER_PROMPTS, f"K2 {sex}-{tier} present")
ok(TIER_PROMPTS[("girl", 6)].startswith("This is the climax"), "K4 girl-6 opens with climax statement")
ok("orgasm" in TIER_PROMPTS[("girl", 5)] and "orgasm" in TIER_PROMPTS[("girl", 6)]
   and "Mid-session" in TIER_PROMPTS[("girl", 3)] and "cum" not in TIER_PROMPTS[("girl", 5)] + TIER_PROMPTS[("girl", 6)], "K5 girl 5-6 say orgasm (not cum); table is session-depth only")

# ================= GROUP L — routing invariants (AST over on-disk file) ======
print("L: routing invariants (source-level)")
import importlib.util as _ilu
LIVES = {
    "_build_forced_view_prompt": True, "_build_burst_tts_prompt": True,
    "_build_forced_tts_prompt": True, "_generate_spam_tts": True,
    "_generate_level_up_tts": True, "_generate_level_config": True,
    "_generate_level_caption": True,
}
livedefs = {}
for node in ast.walk(tree):
    if isinstance(node, ast.ClassDef) and node.name == "AIController":
        for item in node.body:
            if isinstance(item, ast.FunctionDef) and item.name in LIVES:
                livedefs[item.name] = ast.get_source_segment(src, item) or ""
for name, routed in LIVES.items():
    body = livedefs[name]
    called = "self.build_session_prompt(" in body
    ok(called == routed, f"L1 {name} {'routes via' if routed else 'does not route via'} assembler (got {'yes' if called else 'no'})")
ok(src.count("self.build_session_prompt(") == 7, "L2 exactly 7 routed call sites in the class")
ok(src.count("build_session_prompt") == 8, "L3 def + 7 calls = 8 occurrences")
ok("You are {char_name}" not in src, "L4 builder identity lines gone (0 hits)")
ok("User: sex=" not in src, "L5 key=value anatomy lines gone (0 hits)")
ok("Standing rules" not in src, "L6 Standing rules blocks gone (0 hits)")
ok(src.count("_recently_said_block()") == 1, "L7 _recently_said_block() call: assembler only (1)")
# _active_mood_themes: assembler (scene section) + _mood_content_instruction
# (gate check: only emit the instruction when themes exist) = 2 by design.
ok(src.count("_active_mood_themes()") == 2, "L8 _active_mood_themes() calls: assembler + instruction gate (2)")
ok(src.count("_mood_content_instruction()") == 1, "L9 _mood_content_instruction() call: assembler only (1)")
dead = ["_build_system_prompt", "self.system_prompt", "DEFAULT_SYSTEM_PROMPT", "AIAction",
        "CUSTOM_CAPTION_TURNS", "call_ai", "_parse_actions", "execute_actions", "get_state_summary"]
for d in dead:
    ok(d not in src, f"L10 dead name removed: {d}")
ok("_update_custom_captions" not in src and "_custom_captions" not in src, "L11 custom-captions pipeline removed")
ok("card.system_prompt_overlay" in src, "L12 live card overlay call survives")
ok("deque" in src, "L13 deque import still used")
ok(src.count("applied.set()") == 4, "L14 config thread sets applied on ALL 4 exit paths (pack_mode, already-configured, applied, exception)")
ok("applied.wait(timeout=30)" in src, "L15 caption thread time-bounded wait for mood apply")

# ================= GROUP M — full forced-TTS render (byte-exact) ============
print("M: full forced-TTS render vs 3836")
ai_m = mk(breasts="massive", override="close")  # name-only card, girl/massive, L3 denial, close
# (Identity = name-only card: '## Character Identity\nYou are Test.')
expected_full = "\n\n".join([SHARED_3836,
                             "## Character Identity\nYou are Test.",
                             "## The User\nThe user is a GIRL with a TIGHT PUSSY and MASSIVE BREASTS.",
                             "## Session State\nLevel: 3/12\n"
                             + TIER_PROMPTS[("girl", 5)] + "\n"
                             "User state: The user is AT THE EDGE right now, holding back (Level 3 of 12). Reference the level in your line: if it's early, tease how early it is to be this close already. If it's late, tease how long they've taken to get here.\n"
                             "Level context: This is a DENIAL level — every popup is blurred so the user can tell something is there but can't see it properly, and the captions are replaced with denial texts. The denial is in not being allowed to SEE, not just not being allowed to finish. Play to that frustration: they can feel it's there but can't get a clear look."])
rendered = ai_m._build_forced_tts_prompt()
ok(rendered == expected_full + "\n\n---\n\n" + TASK_3836, "M1 full forced-TTS render BYTE-EXACT vs reconstructed 3836")
ok("Close line: True" not in rendered and "Tier5 girl:" not in rendered and "DENIAL:" not in rendered, "M2 no stale diagnostic keys in render")

# L16 — AI theme switching: config prompt offers all six skins
THEME_SIX = ['"Original"', '"Dark"', '"The One"', '"Ransom"', '"Goth"', '"Bimbo"']
ok(all(s in src for s in THEME_SIX) and 'Theme skins for the UI' in src
   and 'pick ONE' in src and 'one of "Original" | "Dark" | "The One" | "Ransom" | "Goth" | "Bimbo"' in src,
   "L16 config prompt lists all 6 theme skins + pick rule")

# L17 — apply block: gated on ai_theme_change + theme_ignore_config, THEMES.get guard
ok(src.count('ai_theme_change') == 1 and 'THEMES.get(theme)' in src
   and 'self.settings.theme = new_theme' in src
   and 'if new_theme is not None and new_theme is not self.settings.theme:' in src,
   "L17 theme apply block present, gated + guarded (count==1)")

# L18 — floors emit Original only; quoted 'Goth' survives ONLY in the prompt field line (1)
ok('theme = "Original" if level' not in src and src.count('"Goth"') == 1, "L18 floor fallback Original-only; quoted Goth only in prompt field line (1)")

# L19 — lenient JSON parse: helper exists + used at ALL 8 model-payload sites
ok('def _parse_json_content' in src and src.count('self._parse_json_content(') == 8
   and 'parsed = json.loads(content)' not in src and 'config = json.loads(content)' not in src,
   "L19 _parse_json_content present, 8 call sites, zero raw content parses")
# ---- L20 — media-bonus scoring overhaul (unit-test the extracted helper) ----
ok([_media_bonus(c, v, a) for c, v, a in
     [(0,0,0),(0,1,0),(0,4,0),(0,5,0),(0,9,0),(0,10,0),(0,19,0),(0,20,0),(0,100,0)]] ==
    [0,1,1,2,2,3,3,4,4], "L20a video buckets (0/1/4/5/9/10/19/20/100)")
ok([_media_bonus(c, v, a) for c, v, a in [(0,0,1),(0,0,2),(0,0,3),(0,0,50)]] ==
    [1,2,3,3], "L20b audio buckets (1/2/3/50)")
ok([_media_bonus(c, v, a) for c, v, a in [(1,0,0),(9,0,0),(10,0,0),(99,0,0)]] ==
    [1,1,2,2], "L20c caption buckets (1/9/10/99)")
ok(_media_bonus(99,100,50) == 6 and _media_bonus(10,20,50) == 6, "L20d sum caps at MEDIA_BONUS_MAX (6)")
ok(_media_bonus(10,20,50, False) == 0 and _media_bonus(0,0,0, False) == 0, "L20e media_impact off -> 0 (AI sole driver)")
ok(AI_INTENSITY_MAX == 20 and MEDIA_BONUS_MAX == 6 and AI_INTENSITY_MAX + MEDIA_BONUS_MAX == 26, "L20f caps: AI 20 + media 6 = 26")
ok(src.count("min(AI_INTENSITY_MAX + MEDIA_BONUS_MAX, avg_intensity + media_bonus)") == 3
   and "video_intensity_bonus" not in src and "hypno_count * 3" not in src,
   "L20g all 3 branches widened cap; video surcharge + hypno scoring gone")
ok('media_impact = bool(getattr(self.settings, "ai_vision_media_impact", 1))' in src
   and "media_bonus = _media_bonus(caption_count, video_count, audio_count, media_impact)" in src,
   "L20h toggle hoisted + helper called in _run_pre_analysis")
ok("intensity {data.get('final_intensity', 'N/A')}/12" not in src, "L20i display /12 suffix removed")

# Render probe for L21j/L21k: exec the two prompt constants + INTENSITY_BANDS, format them
_rp = compile(ast.Module(body=[mod["VISION_PRE_ANALYSIS_PROMPT"]], type_ignores=[]), "<r1>", "exec")
_rq = compile(ast.Module(body=[mod["VISION_MOOD_THEME_PROMPT"]], type_ignores=[]), "<r2>", "exec")
_rn = {"INTENSITY_BANDS": INTENSITY_BANDS}
exec(_rp, _rn)
exec(_rq, _rn)
g_src_render = _rn["VISION_PRE_ANALYSIS_PROMPT"].format(mood_name="M", bands=INTENSITY_BANDS)
g_src_render2 = _rn["VISION_MOOD_THEME_PROMPT"].format(
    mood_name="M", bands=INTENSITY_BANDS, tags="t", descriptions="d", focuses="f")


# ---- L21 — classification scale 1-20 + mood-level theme intensity ----
ok("AI_INTENSITY_MAX = 20" in src and "AI_INTENSITY_MAX = 12" not in src, "L21a scale constant 12 -> 20")
ok('INTENSITY_BANDS = """1-4: SFW / clothed' in src
   and "17-20: Extreme" in src, "L21b shared INTENSITY_BANDS constant (1-4/5-8/9-12/13-16/17-20)")
ok("1-4: SFW / clothed" in src and "5-8: Suggestive" in src and "9-12: Nude / explicit" in src
   and "13-16: Pornographic" in src
   and "1-3: Casual" not in src and "10-12: Intense" not in src and "scale of 1-12" not in src,
   "L21c explicitness/fetish band wording; old 1-12 bands gone")
ok("rate its sexual explicitness on a 1-20 scale" in src
   and "VISION_PRE_ANALYSIS_PROMPT.format(mood_name=mood_name, bands=INTENSITY_BANDS)" in src,
   "L21d per-image prompt: 1-20 header + bands injected via .format")
ok("INTENSITY (mood-level): rate this mood's explicitness on a 1-20 scale" in src
   and "bands=INTENSITY_BANDS," in src, "L21e theme prompt: mood-level intensity section + bands injected")
ok('"theme": "<the explicit theme summary>", "intensity": N' in src, "L21f theme return shape gains intensity field")
ok('theme_intensity = theme_result.get("intensity")' in src
   and "isinstance(theme_intensity, int) and not isinstance(theme_intensity, bool)" in src
   and "avg_intensity = max(1, min(AI_INTENSITY_MAX, theme_intensity))" in src,
   "L21g theme intensity read back, type-guarded, clamped 1..AI_INTENSITY_MAX")
ok("avg_intensity = max(intensities) if intensities else 3" in src
   and "sum(intensities) // len(intensities)" not in src, "L21h fallback = max of per-image scores (mean gone)")
ok("avg_intensity = 9  # Baseline for video-only" in src
   and "avg_intensity = 5  # Lower baseline for audio-only" in src,
   "L21i no-visual baselines rescaled to the 1-20 scale (video 9 / audio 5)")
ok("17-20: Extreme" in g_src_render and "{bands}" not in g_src_render, "L21j render: bands inject, no leftover placeholder")
ok('"intensity": N' in g_src_render2, "L21k render: theme JSON shape with intensity renders clean")
# ---- L22 — playback lock: one audio source at a time (forced view vs queue TTS) ----
_pb_lock = Lock()
_pb_count = 0

def _pb_worker(inst):
    global _pb_count
    for _ in range(3):
        inst._play_tts_file("fake.mp3")
    with _pb_lock:
        _pb_count += 1
    return True

_pb_inst = Live()
_pb_inst._tts_playback_lock = _pb_lock
_pb_inst._tts_active_count = 0
_pb_inst.settings = type("S", (), {"ai_tts_volume": 100})()
sys.modules["audio_playback"] = _ap_stub
_pb_inst._tts_active_lock = Lock()
_pb_inst._tts_active_count = 0
t0 = time.time()
_pb_threads = [threading.Thread(target=_pb_worker, args=(_pb_inst,)) for _ in range(2)]
for t in _pb_threads:
    t.start()
for t in _pb_threads:
    t.join()
_pb_elapsed = time.time() - t0
ok(_pb_count == 2, "L22a two playback threads both complete (no deadlock)")
ok(_PlaybackOverlap._max_active <= 1, f"L22b no overlapping emission (max concurrent={_PlaybackOverlap._max_active})")
ok(_pb_elapsed >= 0.9, f"L22c playback serialized (elapsed={_pb_elapsed:.2f}s >= 0.9s for 6x0.15s)")
ok("self._tts_playback_lock = Lock()" in src, "L22d playback lock declared in init")
ok("with self._tts_playback_lock:" in src, "L22e emitter wraps playback in the lock")
ok("self._tts_active_count += 1" in src, "L22f busy marker still maintained")

print(f"\n{'='*60}")
print(f"ALL {PASS} ASSERTIONS PASSED — P9 smoke suite green")
