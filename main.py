"""Viral 2.5D Live-VFX Animated Story Reels Bot for Yira272/divine-story-reels.

Reuses existing repo secrets (ZERO new keys needed):
- GEMINI_API_KEY (script + strict character matching + balanced category rotation)
- CF_ACCOUNT_ID / CF_API_TOKEN (Cloudflare FLUX.1-schnell 9:16 watermark-free art)
- MAKE_WEBHOOK_URL (Instagram auto-post via GitHub Release asset URL in workflow)
- ELEVENLABS_API_KEY / ELEVENLABS_VOICE_ID (optional; free Edge-TTS MadhurNeural default)

Upgrades over old slideshow version:
- Strict rotation across 6 categories: Cosmic, Gods, Garud Puran, Ramayan, Mahabharat, Vikram Betal
- Live 2.5D VFX engine (rotating golden aura/mandala, volumetric god-rays, rising fire embers & stardust,
  organic camera drift, scene-entry golden flash flare, top retention progress bar)
- Word-by-word animated Hindi karaoke captions (Noto Sans Devanagari Bold via libass)
- Reuses assets/boom.mp3 (hook), assets/whoosh.mp3 (transitions), assets/bgm.mp3 (music)
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import edge_tts
import requests
from google import genai
from gtts import gTTS

from src.ai_video import DEFAULT_MODEL as DEFAULT_FAL_MODEL, choose_ai_video_scenes, generate_ai_video_clip
from src.audio_designer import generate_story_soundtrack, pick_sound_mood
from src.subtitles import build_ass_subtitles
from src.vfx_engine import pick_animation_style, render_animated_scene_clip
from src.voice_engine import strip_audio_tags, synthesize_story_voices
from src.whisper_align import align_scene_captions_whisper

# Secrets from GitHub Actions (exact existing names + optional FAL_KEY for moving characters)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "").strip()
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "").strip()
ELEVENLABS_VOICE_ID = os.environ.get("ELEVENLABS_VOICE_ID", "").strip()
HF_TOKEN = os.environ.get("HF_TOKEN", "").strip()
FAL_KEY = os.environ.get("FAL_KEY", "").strip()
FAL_VIDEO_MODEL = os.environ.get("FAL_VIDEO_MODEL", DEFAULT_FAL_MODEL).strip()
AI_VIDEO_MODE = os.environ.get("AI_VIDEO_MODE", "hybrid").strip().lower()
FORCE_CATEGORY = os.environ.get("FORCE_CATEGORY", "").strip().lower()
DRY_RUN = os.environ.get("DRY_RUN", "false").strip().lower() in {"1", "true", "yes"}

USED_TOPICS_FILE = Path("used_topics.txt")
CATEGORY_STATE_FILE = Path("category_state.json")
STORY_MEMORY_FILE = Path("story_memory.json")
OUT_VIDEO = Path("output.mp4")
OUT_CAPTION = Path("caption.txt")

CATEGORIES = (
    "cosmic",
    "gods",
    "garud_puran",
    "ramayan",
    "mahabharat",
    "vikram_betal",
)

CATEGORY_GUIDES = {
    "cosmic": "Cosmic mysteries & Vedic cosmology (time dilation, Brahma ka 1 din, Yugas, multiverse, 14 Lok, Shiva Tandav & universe, Nasadiya Sukta, Surya dev & light).",
    "gods": "Inspiring divine legends of Hindu Gods (Shiva Neelkanth, Narasimha, Dashavatar, Maa Kali, Ganesh, Hanuman, Kartikeya, Vishnu).",
    "garud_puran": "Gripping Garud Puran secrets about karma, mrityu ke baad ke 24 ghante, Yamraj ke doot, Vaitarni nadi, 13 din ka rahasya, soul journey (avoid repetitive curses!).",
    "ramayan": "Untold Ramayan moments (Jatayu's sacrifice, Ram Setu Nal-Neel, Sanjeevani parvat, Ravan ki 3 galtiyan, Vibhishan, Shabari, Kumbhkaran).",
    "mahabharat": "Epic Mahabharat turning points (Barbareek ke 3 teer, Karna kavach-kundal, Ashwatthama, Abhimanyu Chakravyuh, Krishna Vishwaroop, Vidur neeti, Ghatotkach).",
    "vikram_betal": "Thrilling Vikram Betal story with a sharp riddle/moral dilemma and a jaw-dropping final question asking viewers to comment the answer!",
}

VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
VIDEO_FPS = 30
SUBTITLE_FONT = "Noto Sans"
XFADE_DUR = 0.42


@dataclass
class SceneAudio:
    index: int
    audio_path: Path
    duration: float
    text: str
    caption_text: str = ""
    key_label: str = ""
    word_timings: list[tuple[float, float, str]] | None = None


def get_used_topics() -> list[str]:
    if not USED_TOPICS_FILE.exists():
        return []
    return [line.strip() for line in USED_TOPICS_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_story_memory() -> list[dict]:
    if not STORY_MEMORY_FILE.exists():
        return []
    try:
        data = json.loads(STORY_MEMORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_story_memory(script: dict, category: str) -> None:
    history = load_story_memory()
    first_scene = (script.get("scenes") or [{}])[0]
    history.append(
        {
            "topic": str(script.get("topic", "")).strip(),
            "category": category,
            "hook_style": str(script.get("hook_style", "")).strip(),
            "story_archetype": str(script.get("story_archetype", "")).strip(),
            "sound_mood": str(script.get("sound_mood", "")).strip(),
            "opening_hook": str(first_scene.get("caption_hinglish") or first_scene.get("narration", ""))[:90],
            "next_improvement": str(script.get("next_improvement", "")).strip()[:180],
        }
    )
    STORY_MEMORY_FILE.write_text(
        json.dumps(history[-12:], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def save_used_topic(topic: str, category: str) -> None:
    with USED_TOPICS_FILE.open("a", encoding="utf-8") as f:
        f.write(topic.strip() + "\n")
    CATEGORY_STATE_FILE.write_text(
        json.dumps({"last_category": category}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def pick_next_category() -> str:
    if FORCE_CATEGORY in CATEGORIES:
        return FORCE_CATEGORY
    if CATEGORY_STATE_FILE.exists():
        try:
            last = json.loads(CATEGORY_STATE_FILE.read_text(encoding="utf-8")).get("last_category")
            if last in CATEGORIES:
                return CATEGORIES[(CATEGORIES.index(last) + 1) % len(CATEGORIES)]
        except Exception:
            pass
    return CATEGORIES[len(get_used_topics()) % len(CATEGORIES)]


def _extract_json(text: str) -> dict:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


_ARABIC_URDU_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


_TOPIC_STOPWORDS = {"the", "of", "and", "in", "to", "a", "an", "for", "with", "on", "by", "from", "how", "why", "secret", "story", "legend", "lord", "ka", "ki", "ke", "mein", "aur", "se"}


def _topic_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {w for w in words if len(w) > 2 and w not in _TOPIC_STOPWORDS}


def _is_duplicate_topic(topic: str, used_topics: list[str]) -> str | None:
    norm = (topic or "").strip().lower()
    if not norm:
        return "empty topic"
    new_tok = _topic_tokens(norm)
    for old in used_topics:
        old_norm = old.strip().lower()
        if not old_norm:
            continue
        if norm == old_norm:
            return old
        old_tok = _topic_tokens(old_norm)
        if new_tok and old_tok:
            overlap = len(new_tok & old_tok) / min(len(new_tok), len(old_tok))
            if overlap >= 0.60 and len(new_tok & old_tok) >= 2:
                return old
    return None


def _validate_devanagari_script(data: dict, used_topics: list[str] | None = None) -> str | None:
    """Return error string if script breaks Devanagari rules, repeats a topic, or is too short (<60s)."""
    title = str(data.get("title", "")).strip()
    if not title or _ARABIC_URDU_RE.search(title) or not _DEVANAGARI_RE.search(title):
        return f"invalid title script: {title!r}"
    if used_topics is not None:
        dup = _is_duplicate_topic(str(data.get("topic", "")), used_topics)
        if dup:
            return f"duplicate topic matching used topic {dup!r}"
    scenes = data.get("scenes", [])
    min_scenes = 8 if used_topics is not None else 3
    if len(scenes) < min_scenes:
        return f"returned fewer than {min_scenes} scenes ({len(scenes)})"
    total_words = 0
    for idx, sc in enumerate(scenes):
        narr = str(sc.get("narration", "")).strip()
        if not narr:
            return f"scene {idx + 1} has empty narration"
        if _ARABIC_URDU_RE.search(narr):
            return f"scene {idx + 1} contains forbidden Urdu/Arabic script: {narr[:60]!r}"
        if not _DEVANAGARI_RE.search(narr):
            return f"scene {idx + 1} missing Devanagari Hindi script: {narr[:60]!r}"
        kl = str(sc.get("key_label", "")).strip()
        if kl and _ARABIC_URDU_RE.search(kl):
            return f"scene {idx + 1} key_label contains forbidden Urdu/Arabic script: {kl!r}"
        segs = sc.get("dialogue_segments")
        if isinstance(segs, list):
            for s_idx, seg in enumerate(segs):
                stxt = str(seg.get("text", "")).strip()
                if not stxt:
                    return f"scene {idx + 1} dialogue segment {s_idx + 1} is empty"
                if _ARABIC_URDU_RE.search(stxt) or not _DEVANAGARI_RE.search(stxt):
                    return f"scene {idx + 1} dialogue segment {s_idx + 1} invalid script: {stxt[:40]!r}"
        total_words += len(narr.split())
    if used_topics is not None and total_words < 155:
        return f"story too short ({total_words} Hindi words; need 155-210 for 60-90s Reel)"
    if used_topics is not None and total_words > 215:
        return f"story too long ({total_words} Hindi words; keep 155-210 so Reel stays <= 90s)"
    return None


def generate_script(category: str) -> dict:
    used = get_used_topics()
    memory = load_story_memory()
    recent_hooks = [m.get("hook_style") for m in memory[-4:] if m.get("hook_style")]
    recent_lessons = [m.get("next_improvement") for m in memory[-3:] if m.get("next_improvement")]
    memory_block = ""
    if recent_hooks or recent_lessons:
        memory_block = (
            "\nSELF-IMPROVING STORYTELLING MEMORY (level up over past reels!):\n"
            f"- Avoid repeating these recent hook styles: {recent_hooks}\n"
            f"- Apply these past self-critique lessons right now: {recent_lessons}\n"
            "- Make THIS story sharper, more surprising, more emotional, and more visual than the last one!\n"
        )
    ig_insights_path = Path("ig_insights.json")
    insights_block = ""
    if ig_insights_path.exists():
        try:
            ig = json.loads(ig_insights_path.read_text(encoding="utf-8"))
            if ig.get("analyzed_reels", 0) > 0:
                insights_block = (
                    "\nREAL INSTAGRAM ANALYTICS FROM @eternal.stories.hq (OPTIMIZE FOR MAX REACH!):\n"
                    f"- Avg views: {ig.get('avg_views', 0)} | Avg 3s skip rate: {ig.get('avg_skip_rate')}% | Avg watch time: {ig.get('avg_watch_time_s')}s\n"
                    f"- Top winning Reels to emulate: {ig.get('top_reels', [])[:3]}\n"
                    f"- Weakest Reels to avoid copying: {ig.get('weak_reels', [])[:3]}\n"
                    f"- Manager action items: {ig.get('recommendations', [])[:4]}\n"
                )
        except Exception:
            pass
    guide = CATEGORY_GUIDES[category]

    if not GEMINI_API_KEY:
        print("[script] GEMINI_API_KEY not set — using built-in test story.")
        return {
            "topic": "Garud Puran: Mrityu ke pehle 24 ghante mein aatma ke saath kya hota hai?",
            "title": "मृत्यु के पहले 24 घंटे का रहस्य — गरुड़ पुराण",
            "art_style": "Trendy modern 2D Indian graphic novel illustration, bold clean ink outlines, rich warm cinematic lighting, vibrant saffron-gold and deep indigo palette",
            "characters": {},
            "caption": "Garud Puran ke anusar mrityu ke baad pehle 24 ghante ka gehra rahasya.\n\nApne dost ko bhejo jo aisi kahaniyan pasand karta hai! Comment: Har Har Mahadev\n\n#garudpuran #hindumythology #sanatandharma #indianmythology #reelsindia",
            "scenes": [
                {
                    "narration": "क्या आप जानते हैं, मृत्यु के ठीक बाद पहले चौबीस घंटे में आत्मा के साथ क्या होता है?",
                    "characters_in_scene": [],
                    "image_prompt": "Glowing golden soul rising beneath swirling deep cosmic nebula above an ancient Indian temple at twilight, epic lighting",
                    "motion": "zoom_in",
                },
                {
                    "narration": "गरुड़ पुराण के अनुसार, प्राण छूटते ही आत्मा को अपनी पूरी ज़िंदगी के सारे कर्म एक साथ दिखते हैं।",
                    "characters_in_scene": [],
                    "image_prompt": "Surreal celestial hall of glowing golden mirrors floating in deep indigo space, luminous karma threads radiating outward",
                    "motion": "pan_up",
                },
                {
                    "narration": "कहते हैं कि अच्छे कर्मों वाली आत्मा शांति से जाती है, और अंत में केवल धर्म ही असली साथी रहता है। कमेंट में हर हर महादेव लिखें।",
                    "characters_in_scene": [],
                    "image_prompt": "Majestic radiant golden trishul aura shining above cosmic clouds and stars, deeply spiritual finale",
                    "motion": "zoom_out",
                },
            ],
        }

    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = f"""
Tum ek viral Indian cosmic & Hindu mythology Instagram Reels storyteller aur viewer-psychology expert ho.

TODAY'S MANDATORY CATEGORY: {category.upper()}
CATEGORY FOCUS: {guide}

STRICT SCRIPT / ALPHABET RULE (ZERO EXCEPTIONS):
- "title" AUR har scene ka "narration" 100% शुद्ध देवनागरी हिंदी लिपि (Devanagari Hindi script: अ, आ, क, ख, ग, ज, य...) में ही लिखो!
- Example of CORRECT script: "जब भगवान कृष्ण ने अपनी छोटी उंगली पर गोवर्धन पर्वत उठाया!"
- KABHI BHI Urdu, Arabic, Persian, ya Nastaliq script (ا, ب, ج, ی, گ, و...) ka ek bhi akshar mat likho!
- Avoid Latin letters inside "narration" (numbers write in Hindi words or Devanagari).

ANTI-REPEAT & AUTHENTICITY RULE:
- Koi bilkul NAYA, authentic Puranic/Vedic/Ramayan/Mahabharat/Garud Puran story chuno (NEVER invent fake myths!) jo is list me na ho (EXACT ya similar topic bhi FORBIDDEN hai!): {used[-40:]}.
- Baar-baar "Curse of..." wali kahani mat chuno — aaj strictly **{category.upper()}** focus pe banao!
{memory_block}{insights_block}
STRICT CHARACTER MATCH, ANATOMY & DETAILED SCENE RULE:
- EVERY SINGLE SCENE (ALL 8 to 9 scenes!) MUST show expressive visible mythological characters acting out the EXACT moment in that scene's "narration".
- Har scene me jis character ke baare me "narration" baat kar raha hai, "characters_in_scene" me SIRF un characters ka exact naam likho jo us frame me clearly dikh rahe hain (max 2 main characters per scene, e.g. ["Vishnu"] ya ["Brahma", "Kumbhkaran"]).
- "characters" object = IMMUTABLE CHARACTER DESIGN BIBLE! Har character ke liye exact permanent visual traits likho jo EK BHI scene mein nahi badlenge: exact number of heads & arms, skin color, age, exact beard/clean-shaven/hair style, tilak shape/color, exact golden crown/mukut shape with jewel, exact upper+lower attire colors & jewelry, signature weapon/prop.
- TRADITIONAL VEDIC / PURANIC / ITIHASA CANONICAL LOOKBOOK (100% SHASTRIC ACCURACY — ZERO MODERN/ANIME/WESTERN INVENTIONS!):
  * STRICTLY FORBIDDEN on ALL Indian mythological characters: NO blonde/yellow/blue-green/neon hair, NO European/anime Caucasian faces, NO leather belts/pouches/boots, NO medieval Western plate armor, NO zombie-grey skin, NO Western devil horns! Every human/king/sage/warrior has warm natural Indian brown/wheatish/dusky skin and dark black hair (or pure white for elders/sages/Brahma).
  * **Vanaras** (Hanuman, Sugriva, Bali, Angad, **Nal, Neel**, Jambavan [bear]): Authentic ancient Indian Vanara features — expressive monkey-like muzzle/face, rounded ears, warm golden-brown/reddish-brown fur, long curved tail clearly visible, broad muscular shoulders, saffron/red/gold unstitched silk dhoti, rudraksha/gold armlets, vanamala garland! NEVER draw Vanaras as human boys with colored hair!
  * **Lord Vishnu / Narayan / Narasimha**: Deep raincloud-blue (meghavarna) serene clean-shaven Indian face, vertical white-red Urdhva Pundra tilak, **EXACTLY 4 arms and 1 head** (holding Panchajanya shankh, Sudarshan chakra, Kaumodaki gada, pink lotus), yellow-gold pitambara silk dhoti, tall conical golden Kiritamukuta crown, Kaustubha gem & Vanamala garland.
  * **Lord Ram & Lakshman**: Calm dusk-blue (shyamavarna Ram) / warm fair-wheatish (gaura Lakshman), clean-shaven royal Indian Kshatriya princes, thick black hair tied in jata (forest exile) or ornate golden mukut (Ayodhya), vertical tilak, saffron/tree-bark valkala (in exile/Ram Setu!) or royal silk dhoti (in palace), wooden/golden Kodanda bow & arrow quiver, **EXACTLY 2 arms and 1 head**.
  * **Lord Krishna**: Deep sky/raincloud-blue (shyamavarna), dark curly black hair with peacock feather (morpankh), yellow silk pitambara dhoti, wooden bansuri flute, Vaijayanti flower garland, vertical tilak, **EXACTLY 2 arms and 1 head**.
  * **Lord Shiva / Mahadev**: Camphor-fair ash-smeared (bhasma) skin, dark matted hair (jata) with crescent moon & Ganga stream, vertical third eye, serpent Vasuki around neck, rudraksha malas, tiger-skin lower garment, Trishul & Damru, **EXACTLY 2 arms and 1 head**.
  * **Lord Brahma**: **4 heads (3 clearly visible symmetrically) and 4 arms**, pure white beard, warm golden-fair skin, white-and-gold or crimson silk robes, seated on blooming pink lotus, holding palm-leaf Vedas manuscripts, kamandalu & akshamala rosary.
  * **Rishis / Sages** (Vashistha, Vishwamitra, Narad, Valmiki, Dadhichi, Markandeya): Warm Indian wheat/brown skin, black or pure white hair tied in topknot (shikha/jata), simple unstitched saffron/white dhoti & uttariya, sacred thread (janeu), rudraksha, wooden kamandalu (or Mahati veena for Narad). **NO crowns on ascetic sages!**
  * **Asuras / Rakshasas** (Ravan, Kumbhkaran, Hiranyakashipu, Madhu, Kaitabha): Regal dusky/dark-bronze ancient Indian complexion (NOT zombie grey!), thick black hair & moustache/beard, gold Indian mukut & crimson/gold silk dhoti, traditional Indian gada/sword/bow. **Kumbhkaran: EXACTLY 2 arms, 1 head** (giant muscular warrior). **Ravan: 10 crowned heads neatly arched symmetrically around 1 central head.**
  * **Yamaraj / Yamdoot / Shani**: Deep dusky/dark-blue regal ancient Indian complexion, golden crown, red/black silk dhoti, golden gada/danda or coiled pasha rope, commanding calm gaze.
  * **Devi / Goddesses** (Lakshmi, Saraswati, Parvati, Durga, Kali, Sita): Traditional Indian silk saree with zari border, bindi/sindoor/gold ornaments, authentic vahanas & props (Lakshmi: red saree, pink lotus; Saraswati: white saree, veena, white swan; Sita: saffron/red saree).
  * **Kings / Queens** (Vikramaditya, Harishchandra, Dasharath, Yudhishthira, Arjuna, Karna): Warm Indian brown/wheat skin, dark black hair, traditional Kshatriya tilak, unstitched silk dhoti & uttariya, ornate Indian mukut, gold/pearl necklaces, **EXACTLY 2 arms and 1 head**.
- "image_prompt" MUST describe a **RICH, CINEMATIC, HIGHLY DETAILED 3-LAYER SCRIPTURE-ACCURATE ENVIRONMENT** matching the EXACT original text (Vedas / Puranas / Valmiki Ramayan / Mahabharat):
  1. **Foreground:** water ripples, lotus petals, glowing brass oil lamps/diyas, carved marble steps, drifting embers/sparks, stone railings, sacred kusha grass, or ancient boulder stones.
  2. **Midground:** exact camera angle (wide / medium / low-angle confrontation / emotional close-up — vary across scenes!), exact character pose & facial expression, exact scripture props (palm-leaf Vedas, Kodanda bow, inscribed Ram Setu stones, sacred yagna fire kund, Sheshnag coils, royal throne, golden rath chariot).
  3. **Background:** authentic ancient Indian scripture setting — Rishikesh/Dandaka forest ashram, golden Lanka domes, Ayodhya palace pillars, Himalayan snowy Kailash peaks, cosmic Kshirsagar milky ocean & starry nebulae, Kurukshetra battlefield banners — keeping **ONLY the top 25% sky relatively clean** for the gold Devanagari keyword plaque!

MANDATORY 60-90 SECOND COMPLETE VIRAL STORY FORMULA (EXACTLY 8 TO 9 SCENES, 165-205 HINDI WORDS TOTAL — KAHANI PURI HONI CHAHIYE, 90s SE ZYADA LAMBI NAHI!):
1. Scene 1 (emotion: "hook"): FIRST 6-7 WORDS = INSTANT CURIOSITY PUNCH + gripping tease! (15-20 Hindi words)
2. Scene 2 (emotion: "awe" or "calm"): Serene cosmic setting & main deity/character introduction (clear visual anchor!). (19-24 words)
3. Scene 3 (emotion: "suspense"): How the situation begins — who, where, why it mattered. (19-24 words)
4. Scene 4 (emotion: "suspense"): Conflict / threat / striking scale or mystery deepens. (19-24 words)
5. Scene 5 (emotion: "intense"): The fateful vow, pride, boon, or dangerous mistake (`घमंड` / `वरदान` / `छल`). (19-24 words)
6. Scene 6 (emotion: "emotional"): Emotional stakes — helpless gods/people/devotee facing the crisis. (19-24 words)
7. Scene 7 (emotion: "dramatic"): The goosebump clever twist / climax turning point! (20-25 words)
8. Scene 8 (emotion: "calm" or "awe"): COMPLETE resolution, deeper moral meaning ("ise humein yeh seekh milti hai..."). (19-24 words)
9. Scene 9 (optional, emotion: "calm"): Subtle loop-back line echoing Scene 1 + comment question ('Kya aapko ye katha pehle se pata thi?' / 'Har Har Mahadev') + DM share trigger! (16-20 words)

HUMAN VOICEOVER, HINGLISH CAPTIONS & GOLD KEYWORD PLAQUE RULE:
- "narration": Natural, measured, evocative Devanagari Hindi (देवनागरी हिंदी) — clear explanatory storytelling with dramatic pauses (`...`, `—`), questions (`?`), and emphasis (`!`).
- TOTAL TARGET: strictly **165 to 205 Devanagari Hindi words** across 8-9 scenes (so video reliably runs **65 to 86 seconds**!).
- DO NOT write [brackets] or <tags> inside "narration"; put the feeling ONLY in the "emotion" field!
- "caption_hinglish": Exact natural Roman-Hindi (Hinglish) transliteration of "narration" with `...` pauses preserved, NO Devanagari, NO emojis!
- **CHARACTER DIALOGUE RULE (MAKES STORIES FEEL ALIVE LIKE A MOVIE!):**
  * Pick **2 to 4 key dramatic scenes** (e.g., boon scene, angry challenge, warning, emotional plea, clever twist!) and include a `"dialogue_segments"` array where the **narrator sets up the line AND the actual character speaks their own dignified Hindi dialogue**!
  * Example: narrator says `"तब नारायण मुस्कुराकर बोले..."`, then Vishnu speaks `"तुम्हारे पराक्रम से मैं प्रसन्न हूँ... जो वरदान चाहो, माँग लो!"`
  * Also keep `"narration"` and `"caption_hinglish"` matching the combined spoken text of all segments in that scene (total words across all scenes STILL strictly **165–205 Hindi words**!).
  * Valid `"voice_role"` values: `narrator`, `divine_male` (Vishnu/Ram/Shiva/Krishna — deep + divine echo), `villain_male` (Ravan/Kumbhkaran/asuras — booming deep voice), `elder_male` (Brahma/sages/elders — wise slow voice), `young_male` (Arjuna/Prahlad/youthful heroes), `female` (Sita/Draupadi/devotees), `divine_female` (Lakshmi/Saraswati/Parvati/Durga), `villain_female` (Surpanakha/Holika).
  * On non-dialogue scenes, omit `"dialogue_segments"` or leave it `[]`.
- "key_label": 1-2 short Devanagari Hindi memory-anchor words shown inside a glowing gold-bordered plum plaque above the character (e.g. "योग निद्रा", "मधु", "कैटभ", "घमंड", "वरदान", "छल", "संकट", "अंत"). Leave "" only if unnecessary!
- "title_hinglish": Ultra-short viral 3-4 word Roman-Hindi banner title (double-check spelling! e.g. "KUMBHKARAN KI NEEND", "VED KAISE BACHE?", "5000 SAAL YUDDH").
- "location_badge": 1-2 word realm/location pill label (e.g. "KSHIRSAGAR", "BRAHMALOK", "VAIKUNTH", "KAILASH", "LANKA").
- Valid "emotion" values: hook, dramatic, suspense, whisper, intense, awe, sad, emotional, calm.
- Valid "sfx_cue" values: boom, whoosh, bell, thunder, shankh, heartbeat, riser, sparkle, none.
- Valid "hook_style" values: shock_number, paradox_question, dialogue_drop, forbidden_secret, warning_omen, ironic_mistake.
- Valid "story_archetype" values: cosmic_scale, sacrifice_twist, karma_secret, origin_legend, moral_dilemma, hidden_battle.

LOCKED VISUAL STYLE (richly detailed cinematic 2D digital vector illustration of Hindu mythology — NO 3D render, NO sparse empty flat background, NO photorealism!):
"Richly detailed 2D cel-shaded digital vector illustration of Hindu mythology, uniform crisp dark ink outlines, ornate authentic ancient Indian architecture and cosmic scenery, layered foreground-midground-background storytelling depth, atmospheric volumetric sunbeams, glowing floating embers/diyas/lotus petals and starry sky gradients, vibrant jewel-toned royal outfits and intricate golden crowns with red jewels, characters placed in the lower-middle 60% with clean uncluttered sky headroom in the top 25% for plaque text, vertical 9:16 composition"

Return STRICT JSON only (no markdown fences):
{{
  "topic": "Short unique English topic name (for used_topics.txt)",
  "title": "छोटा आकर्षक देवनागरी हिंदी शीर्षक",
  "title_hinglish": "5000 SAAL YUDDH",
  "location_badge": "KSHIRSAGAR",
  "hook_style": "shock_number",
  "story_archetype": "hidden_battle",
  "next_improvement": "One crisp tip (max 20 words) to make the NEXT reel's storytelling even stronger",
  "animation_style": "One of: cosmic_nebula, sacred_fire, mystic_horror, divine_radiance",
  "sound_mood": "One of: cosmic_synth, epic_war, dark_mystery, divine_devotional",
  "art_style": "Richly detailed 2D cel-shaded digital vector illustration of Hindu mythology, uniform crisp dark ink outlines, ornate authentic ancient Indian architecture and cosmic scenery, layered foreground-midground-background storytelling depth, atmospheric volumetric sunbeams, glowing floating embers/diyas/lotus petals and starry sky gradients, vibrant jewel-toned outfits and intricate golden crowns with red jewels, characters placed in the lower-middle 60% with clean uncluttered sky headroom in the top 25% for plaque text, vertical 9:16 composition",
  "characters": {{
    "CharacterName": "EXACTLY [N] arms and [M] head(s), exact age, skin tone, face & beard/hair, tilak, exact golden mukut design, exact dhoti/angavastra colors, gold jewelry, signature weapon/prop (IMMUTABLE across ALL scenes)"
  }},
  "caption": "Hindi/Hinglish question hook + 2-line epic tease + comment question + DM share line + ONLY 4-5 targeted hashtags",
  "scenes": [
    {{
      "narration": "प्राकृतिक भावनात्मक देवनागरी हिंदी कहानी की पंक्तियाँ ... — ! ?",
      "caption_hinglish": "Natural viral Hinglish line matching narration ... ! ?",
      "key_label": "वरदान",
      "emotion": "dramatic",
      "sfx_cue": "shankh",
      "characters_in_scene": ["CharacterName"],
      "image_prompt": "Richly detailed 3-layer scene: Foreground details, Midground camera angle/pose/action/props matching narration verbatim, Background authentic temple/palace/cosmic scenery with mood-matched sky lighting, top 25% sky relatively clean",
      "motion": "zoom_in"
    }}
  ]
}}
Valid `motion` values: zoom_in, zoom_out, pan_up, pan_down.
"""

    models_to_try = ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4-hydrogen")
    last_err: Exception | None = None
    for model_name in models_to_try:
        for attempt in range(3):
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config={"response_mime_type": "application/json"},
                )
                data = _extract_json(resp.text)
                script_err = _validate_devanagari_script(data, used_topics=used)
                if script_err is None:
                    total_w = sum(len(str(s.get("narration", "")).split()) for s in data.get("scenes", []))
                    print(f"[script] Accepted {len(data['scenes'])} scenes, {total_w} Hindi words via {model_name}")
                    return _audit_scripture_accuracy(client, data, category, used)
                last_err = RuntimeError(f"{model_name} failed validation: {script_err}")
                print(f"[script] {model_name} attempt {attempt + 1}/3 rejected ({script_err}); retrying...")
                time.sleep(3)
            except Exception as exc:
                last_err = exc
                print(f"[script] {model_name} attempt {attempt + 1}/3 failed: {exc}")
                if "404" in str(exc) or "NOT_FOUND" in str(exc):
                    break
                time.sleep(8)

    raise RuntimeError(f"Gemini script generation failed: {last_err}")


def _audit_scripture_accuracy(client, data: dict, category: str, used_topics: list[str]) -> dict:
    """Fast FREE second-pass Vedic/Puranic Scholar check ensuring authentic character & scene fidelity."""
    audit_prompt = f"""
You are a strict Sanskrit scholar of the Vedas, Puranas, Valmiki Ramayan, and Mahabharat.
Audit and DIRECTLY FIX the JSON below for 100% authentic scripture accuracy ({category.upper()}):

CHECKLIST (fix anything wrong immediately — keep exact JSON schema, narration length 165-205 Hindi words, pure Devanagari in title/narration/key_label!):
1. **Species & Race Accuracy:**
   - Nal, Neel, Hanuman, Sugriva, Bali, Angad = VANARAS (expressive monkey-like face/muzzle, golden-brown/reddish-brown fur, long curved tail, silk dhoti, NEVER human anime boys!).
   - Jambavan = giant bear warrior. Jatayu/Sampati = divine giant eagles.
2. **NO Western / Anime / Modern Hallucinations:**
   - Remove ANY blonde/yellow/blue-green/neon hair, European/Caucasian faces, leather belts/pouches/boots, medieval plate armor, zombie-grey skin, or devil horns!
   - Humans/warriors/kings have warm Indian brown/wheat/dusky skin and natural black hair (pure white for elders/sages/Brahma).
3. **Exact Traditional Iconography & Anatomy:**
   - Standard warriors/humans/Vanaras/sages/Shiva: EXACTLY 2 arms, 1 head.
   - Vishnu/Narayan/Narasimha: 4 arms (shankh, chakra, gada, lotus), dark raincloud-blue skin, yellow pitambara, tall conical Kiritamukuta crown.
   - Brahma: 4 heads (3 visible), 4 arms, white beard, pink lotus, palm-leaf Vedas.
   - Ravan: 10 crowned heads symmetrically arched. Kumbhkaran: giant warrior, EXACTLY 2 arms, 1 head.
   - Ascetic Rishis/Sages: NO crowns — topknot (jata/shikha), janeu, simple saffron/white dhoti.
   - Ram in exile / Ram Setu: saffron/tree-bark valkala (NOT gold palace armor).
4. **Scene-to-Scripture Accuracy:**
   - Ensure every scene's `image_prompt` matches the ACTUAL event, era, weapon, attire, and setting described in the original scripture (with rich foreground/midground/background details and clean top 25% sky).
   - Verify `title_hinglish` spelling (e.g. "NEEND" not "NEED").
5. **Preserve Multi-Voice Character Dialogues:**
   - Keep `dialogue_segments` intact (2-4 dramatic scenes with narrator + distinct character spoken Hindi lines and valid `voice_role`) and refine any character line so it sounds authentic & dignified!

Return ONLY the corrected strict JSON object:
{json.dumps(data, ensure_ascii=False)}
"""
    for model_name in ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4-hydrogen"):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=audit_prompt,
                config={"response_mime_type": "application/json"},
            )
            audited = _extract_json(resp.text)
            if _validate_devanagari_script(audited, used_topics=used_topics) is None:
                print(f"[audit] Scripture accuracy verified & refined via {model_name}")
                return audited
            print(f"[audit] {model_name} output failed validation; trying next/fallback.")
        except Exception as exc:
            print(f"[audit] {model_name} skipped: {str(exc)[:140]}")
    print("[audit] Keeping original validated script (audit pass unavailable).")
    return data


_CF_QUOTA_EXHAUSTED = False
_CF_KLEIN9B_EXHAUSTED = False
_HF_ZEROGPU_EXHAUSTED = False
_HF_IMAGE_CLIENTS: dict[str, object] = {}


def _prepare_cf_ref_jpeg(path: Path, max_w: int = 448, max_h: int = 784) -> bytes | None:
    """Compress a reference frame to a crisp lightweight JPEG (~0.35 MP) for FLUX.2 multi-ref locking."""
    import io
    from PIL import Image

    try:
        if not path.exists() or path.stat().st_size < 5_000:
            return None
        with Image.open(path) as img:
            rgb = img.convert("RGB")
            rgb.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=86, optimize=True)
            return buf.getvalue()
    except Exception as exc:
        print(f"[visuals] Could not encode reference image {path.name}: {exc}")
        return None


def _call_cf_flux2(
    model_id: str,
    prompt: str,
    out_path: Path,
    *,
    seed: int = 42,
    width: int = 768,
    height: int = 1344,
    ref_images: list[bytes] | None = None,
) -> tuple[bool, str]:
    """Call Cloudflare Workers AI FLUX.2 [klein] using required multipart/form-data."""
    url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{model_id}"
    headers = {"Authorization": f"Bearer {CF_API_TOKEN}"}
    files: list[tuple[str, tuple]] = [
        ("prompt", (None, prompt)),
        ("width", (None, str(width))),
        ("height", (None, str(height))),
        ("seed", (None, str(seed))),
    ]
    for idx, ref_bytes in enumerate((ref_images or [])[:4]):
        files.append((f"input_image_{idx}", (f"ref_{idx}.jpg", ref_bytes, "image/jpeg")))

    r = requests.post(url, headers=headers, files=files, timeout=120)
    if r.status_code == 200:
        b64_img = r.json().get("result", {}).get("image")
        if b64_img:
            out_path.write_bytes(base64.b64decode(b64_img))
            return True, "ok"
        return False, "empty image field"
    return False, f"HTTP {r.status_code}: {r.text[:200]}"


def _extract_gradio_image_path(result: object) -> str | None:
    item = result[0] if isinstance(result, (tuple, list)) and result else result
    if isinstance(item, dict):
        return item.get("path") or item.get("url")
    if isinstance(item, str) and item:
        return item
    return None


def _save_image_result(src: str, out_path: Path) -> bool:
    import shutil
    from PIL import Image

    try:
        if src.startswith(("http://", "https://")):
            r = requests.get(src, timeout=60)
            r.raise_for_status()
            tmp = out_path.with_suffix(".dl")
            tmp.write_bytes(r.content)
            src_path = tmp
        else:
            src_path = Path(src)
        if not src_path.exists() or src_path.stat().st_size < 10_000:
            return False
        if src_path.suffix.lower() == ".png":
            shutil.copyfile(src_path, out_path)
        else:
            Image.open(src_path).convert("RGB").save(out_path, format="PNG")
        return out_path.exists() and out_path.stat().st_size > 10_000
    except Exception as exc:
        print(f"[visuals] Failed saving HF image result: {exc}")
        return False


def _generate_hf_space_image(full_prompt: str, out_path: Path, seed: int = 42) -> str | None:
    """FREE Hugging Face ZeroGPU image fallback using existing HF_TOKEN (zero new keys!)."""
    global _HF_ZEROGPU_EXHAUSTED
    if _HF_ZEROGPU_EXHAUSTED:
        return None
    try:
        from gradio_client import Client
    except Exception as exc:
        print(f"[visuals] gradio_client unavailable: {exc}")
        return None

    spaces = (
        "black-forest-labs/FLUX.1-schnell",
        "multimodalart/FLUX.1-merged",
        "ByteDance/SDXL-Lightning",
    )
    for space_id in spaces:
        try:
            client = _HF_IMAGE_CLIENTS.get(space_id)
            if client is None:
                client = Client(space_id, token=HF_TOKEN or None, verbose=False)
                _HF_IMAGE_CLIENTS[space_id] = client

            if space_id == "black-forest-labs/FLUX.1-schnell":
                res = client.predict(
                    prompt=full_prompt,
                    seed=seed,
                    randomize_seed=True,
                    width=768,
                    height=1344,
                    num_inference_steps=4,
                    api_name="/infer",
                )
            elif space_id == "multimodalart/FLUX.1-merged":
                res = client.predict(
                    prompt=full_prompt,
                    seed=seed,
                    randomize_seed=True,
                    width=768,
                    height=1344,
                    guidance_scale=3.5,
                    num_inference_steps=8,
                    api_name="/infer",
                )
            else:  # ByteDance/SDXL-Lightning
                res = client.predict(
                    prompt=full_prompt,
                    ckpt="4-Step",
                    api_name="/generate_image",
                )

            img_src = _extract_gradio_image_path(res)
            if img_src and _save_image_result(img_src, out_path):
                print(f"[visuals] SUCCESS from FREE HF Space '{space_id}' ({out_path.stat().st_size // 1024} KB)")
                return space_id
            print(f"[visuals] HF Space '{space_id}' returned no valid image: {res}")
        except Exception as exc:
            msg = str(exc)
            print(f"[visuals] HF Space '{space_id}' unavailable: {msg[:220]}")
            if "zerogpu runs limit" in msg.lower():
                _HF_ZEROGPU_EXHAUSTED = True
                print("[visuals] HF ZeroGPU daily quota reached — skipping remaining HF image calls.")
                return None
    return None


def generate_ai_image(
    prompt: str,
    art_style: str,
    out_path: Path,
    seed: int = 42,
    ref_paths: list[Path] | None = None,
    prefer_quality: bool = False,
) -> bool:
    """Generate crisp 9:16 2D character-locked art via Cloudflare FLUX.2 [klein], with automatic fallbacks."""
    global _CF_QUOTA_EXHAUSTED, _CF_KLEIN9B_EXHAUSTED

    ref_bytes_list: list[bytes] = []
    for rp in (ref_paths or [])[:2]:
        data = _prepare_cf_ref_jpeg(rp)
        if data:
            ref_bytes_list.append(data)

    ref_prefix = (
        "STRICT CHARACTER IDENTITY LOCK: Preserve the EXACT same character face, skin tone, facial hair/beard, "
        "tilak, crown shape & jewel, exact number of heads and arms, jewelry, and exact garment colors from the provided "
        "reference character portrait(s) — NEVER redesign, alter age, add extra limbs, or swap outfits! "
        "Now render that EXACT character inside a richly detailed, story-accurate new scene with authentic ancient Indian "
        "background architecture/scenery, new camera angle, and natural expressive pose: "
        if ref_bytes_list
        else ""
    )

    base_prompt = (
        f"{prompt}, {art_style}, "
        "richly detailed 2D cel-shaded digital vector illustration of Hindu mythology, "
        "uniform crisp dark ink outlines, layered foreground-midground-background depth, "
        "ornate authentic ancient Indian environment (temple carvings, palace pillars, lotus waters, glowing diyas, "
        "atmospheric volumetric sunbeams, floating embers, starry sky gradients), "
        "anatomically accurate hands and limbs, serene expressive faces, clean uncluttered top 25% sky headroom, "
        "vertical 9:16 portrait composition, "
        "no extra arms, no extra hands, no extra fingers, no extra heads, no merged faces, no costume swap, "
        "no deformed anatomy, no blonde hair, no blue-green hair, no neon hair, no European anime face, "
        "no leather belt or pouch, no medieval European plate armor, no zombie grey skin, no Western devil horns, "
        "no chibi toddler look, no 3D render, no photorealism, no text, no watermark"
    )
    ref_prompt = f"{ref_prefix}{base_prompt}" if ref_bytes_list else base_prompt

    # 1. Primary (FREE): Cloudflare Workers AI FLUX.2 [klein] (9B hero anchor -> 4B character-locked scenes!)
    if CF_ACCOUNT_ID and CF_API_TOKEN and not _CF_QUOTA_EXHAUSTED:
        cf_models: list[tuple[str, list[bytes]]] = []
        if prefer_quality and not _CF_KLEIN9B_EXHAUSTED and not ref_bytes_list:
            cf_models.append(("@cf/black-forest-labs/flux-2-klein-9b", []))
        if ref_bytes_list:
            cf_models.append(("@cf/black-forest-labs/flux-2-klein-4b", ref_bytes_list))
        cf_models.append(("@cf/black-forest-labs/flux-2-klein-4b", []))

        for model_id, refs in cf_models:
            tag = f"{model_id}{f' (refs={len(refs)})' if refs else ''}"
            call_prompt = ref_prompt if refs else base_prompt
            for attempt in range(2):
                try:
                    ok, msg = _call_cf_flux2(
                        model_id,
                        call_prompt,
                        out_path,
                        seed=seed,
                        width=768,
                        height=1344,
                        ref_images=refs,
                    )
                    if ok:
                        print(f"[visuals] SUCCESS from CF {tag} ({out_path.stat().st_size // 1024} KB)")
                        return True
                    print(f"[visuals] CF {tag} attempt {attempt + 1}/2 failed: {msg}")
                    low = msg.lower()
                    if "429" in msg and "daily free allocation" in low:
                        _CF_QUOTA_EXHAUSTED = True
                        print("[visuals] CF daily neuron quota hit — switching remaining scenes to FREE HF ZeroGPU Spaces!")
                        break
                    if "flux-2-klein-9b" in model_id and any(k in low for k in ("403", "404", "not found", "unauthorized", "billing")):
                        _CF_KLEIN9B_EXHAUSTED = True
                        break
                    if refs and "400" in msg:
                        # Retry immediately without reference images on next entry
                        break
                except Exception as exc:
                    print(f"[visuals] CF {tag} attempt {attempt + 1}/2 error: {exc}")
                time.sleep(2)
            if _CF_QUOTA_EXHAUSTED:
                break

        # 2. Legacy CF Backup: FLUX.1-schnell (JSON endpoint) if FLUX.2 failed for non-quota reasons
        if not _CF_QUOTA_EXHAUSTED:
            url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/black-forest-labs/flux-1-schnell"
            headers = {"Authorization": f"Bearer {CF_API_TOKEN}", "Content-Type": "application/json"}
            payload = {"prompt": base_prompt, "steps": 4}
            for attempt in range(2):
                try:
                    r = requests.post(url, headers=headers, json=payload, timeout=120)
                    if r.status_code == 200:
                        b64_img = r.json().get("result", {}).get("image")
                        if b64_img:
                            out_path.write_bytes(base64.b64decode(b64_img))
                            print(f"[visuals] SUCCESS from CF flux-1-schnell fallback ({out_path.stat().st_size // 1024} KB)")
                            return True
                    print(f"[visuals] CF FLUX.1 fallback attempt {attempt + 1}/2 returned {r.status_code}: {r.text[:160]}")
                    if r.status_code == 429 and "daily free allocation" in r.text.lower():
                        _CF_QUOTA_EXHAUSTED = True
                        break
                except Exception as exc:
                    print(f"[visuals] CF FLUX.1 fallback attempt {attempt + 1}/2 error: {exc}")
                time.sleep(2)

    # 3. FREE Backup: Hugging Face ZeroGPU FLUX.1-schnell / FLUX.1-merged / SDXL-Lightning
    if _generate_hf_space_image(base_prompt, out_path, seed=seed):
        return True

    return False


def get_duration(path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    return max(0.5, float(subprocess.check_output(cmd, text=True).strip()))


def generate_voice(text: str, out_path: Path) -> None:
    """Use optional ElevenLabs if ELEVENLABS_VOICE_ID set, else free Edge-TTS MadhurNeural with retries + gTTS fallback."""
    if ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID and os.environ.get("TTS_PROVIDER", "edge").lower() == "elevenlabs":
        try:
            r = requests.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}",
                headers={"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": "application/json", "Accept": "audio/mpeg"},
                json={
                    "text": text,
                    "model_id": "eleven_multilingual_v2",
                    "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.35},
                },
                timeout=60,
            )
            r.raise_for_status()
            out_path.write_bytes(r.content)
            return
        except Exception as exc:
            print(f"[tts] ElevenLabs failed, falling back to Edge-TTS: {exc}")

    voice = os.environ.get("EDGE_TTS_VOICE", "hi-IN-MadhurNeural")

    async def _run() -> None:
        comm = edge_tts.Communicate(text=text, voice=voice, rate="+10%", pitch="-4Hz")
        await comm.save(str(out_path))

    for attempt in range(3):
        try:
            asyncio.run(_run())
            return
        except Exception as exc:
            print(f"[tts] edge-tts attempt {attempt + 1}/3 failed: {exc}")
            time.sleep(1.5 * (attempt + 1))

    print("[tts] Falling back to gTTS Hindi...")
    gTTS(text=text, lang="hi", slow=False).save(str(out_path))


def _mix_scene_audio(voice_path: Path, out_audio: Path, duration: float, scene_idx: int, sound_mood: str) -> None:
    """Keep narration crisp; optionally layer subtle boom/whoosh accents on epic_war stories."""
    sfx_path = Path("assets/boom.mp3" if scene_idx == 0 else "assets/whoosh.mp3")
    if sound_mood == "epic_war" and sfx_path.exists():
        cmd = [
            "ffmpeg", "-y",
            "-i", str(voice_path),
            "-i", str(sfx_path),
            "-filter_complex",
            "[0:a]volume=1.45,apad[vo];[1:a]volume=0.20[sfx];[vo][sfx]amix=inputs=2:duration=first:normalize=0[a]",
            "-map", "[a]",
            "-t", f"{duration:.3f}",
            "-c:a", "libmp3lame", "-q:a", "2", "-ar", "44100", "-ac", "2",
            str(out_audio),
        ]
    else:
        cmd = [
            "ffmpeg", "-y",
            "-i", str(voice_path),
            "-af", "volume=1.45,apad",
            "-t", f"{duration:.3f}",
            "-c:a", "libmp3lame", "-q:a", "2", "-ar", "44100", "-ac", "2",
            str(out_audio),
        ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


LOCKED_ART_STYLE = (
    "Richly detailed 2D cel-shaded digital vector illustration of Hindu mythology, "
    "uniform crisp dark ink outlines, graceful accurate adult anatomy and iconic proportions, "
    "layered foreground-midground-background storytelling environment with ornate ancient Indian palace pillars, "
    "carved temple spires, cosmic milky oceans, glowing brass oil lamps, lotus clusters, floating embers or stardust, "
    "dramatic volumetric golden-hour or cosmic purple-indigo twilight lighting, vibrant jewel-toned silk garments and "
    "intricate golden crowns with red jewels, characters placed in the lower-middle 60% with clean uncluttered sky headroom "
    "in the top 25% for plaque text, no 3D render, no photorealism, no extra arms or merged heads, vertical 9:16 composition"
)


def _generate_character_anchors(
    characters: dict[str, str],
    scenes: list[dict],
    art_style: str,
    temp_dir: Path,
) -> dict[str, Path]:
    """Pre-generate 1 clean canonical solo portrait sheet per recurring character (max 3).

    Guarantees that even if Scene 1 is a wide multi-character shot or battle, EVERY recurring
    deity/hero/villain keeps the EXACT same face, skin tone, beard, crown, arm count & outfit
    across all scenes!
    """
    counts: dict[str, int] = {}
    for sc in scenes:
        for raw_n in sc.get("characters_in_scene") or []:
            n = str(raw_n).strip()
            if n and n in characters:
                counts[n] = counts.get(n, 0) + 1

    recurring = [name for name, cnt in sorted(counts.items(), key=lambda kv: -kv[1]) if cnt >= 2][:3]
    anchors: dict[str, Path] = {}
    for idx, name in enumerate(recurring):
        safe = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_") or f"char{idx}"
        out_p = temp_dir / f"char_anchor_{idx}_{safe}.png"
        desc = str(characters[name]).strip()
        sheet_prompt = (
            f"Canonical character design reference portrait of {name} alone, centered front-facing three-quarter waist-up pose, "
            f"neutral calm heroic expression, full unobstructed silhouette on a soft uncluttered twilight indigo-peach sky backdrop: "
            f"{desc}"
        )
        print(f"  [char_sheet] Pre-generating locked reference sheet {idx + 1}/{len(recurring)} for '{name}' (appears in {counts[name]} scenes)...")
        ok = generate_ai_image(
            sheet_prompt,
            art_style,
            out_p,
            seed=4100 + idx * 97,
            ref_paths=None,
            prefer_quality=(idx == 0),
        )
        if ok:
            anchors[name] = out_p
    return anchors


def _merge_clips_with_smooth_xfade(
    clip_paths: list[Path],
    audio_durations: list[float],
    out_video: Path,
    animation_style: str,
    xfade_dur: float = XFADE_DUR,
) -> None:
    """Join clips with smooth cross-dissolves and gentle slide transitions synced to exact audio durations.

    Each clip except the last is rendered with +xfade_dur tail padding, so overlapping by xfade_dur
    at cumulative audio boundaries yields ZERO voice overlap and exact 1:1 caption/SFX sync!
    """
    if len(clip_paths) == 1:
        subprocess.run(["ffmpeg", "-y", "-i", str(clip_paths[0].resolve()), "-c", "copy", str(out_video)], check=True)
        return

    if animation_style in ("sacred_fire", "epic_war"):
        transitions = ("fade", "smoothleft", "dissolve", "smoothright")
    else:
        transitions = ("fade", "dissolve", "smoothleft", "fade", "smoothright")

    inputs: list[str] = []
    for cp in clip_paths:
        inputs.extend(["-i", str(cp.resolve())])

    fc_parts: list[str] = []
    for idx in range(len(clip_paths)):
        fc_parts.append(f"[{idx}:v]fps={VIDEO_FPS},format=yuv420p,settb=AVTB[v{idx}]")

    prev = "v0"
    offset = 0.0
    for idx in range(1, len(clip_paths)):
        offset += float(audio_durations[idx - 1])
        tr = transitions[(idx - 1) % len(transitions)]
        nxt = f"v{idx}"
        out_lbl = "vout" if idx == len(clip_paths) - 1 else f"xf{idx}"
        fc_parts.append(
            f"[{prev}][{nxt}]xfade=transition={tr}:duration={xfade_dur:.3f}:offset={offset:.3f}[{out_lbl}]"
        )
        prev = out_lbl

    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(fc_parts),
        "-map", "[vout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-pix_fmt", "yuv420p", "-r", str(VIDEO_FPS),
        str(out_video),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"[xfade] Smooth transition render failed ({res.stderr[-240:]}); falling back to hard concat.")
        v_list = out_video.parent / "video_list.txt"
        v_list.write_text("\n".join(f"file '{p.resolve()}'" for p in clip_paths) + "\n", encoding="utf-8")
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(v_list), "-c", "copy", str(out_video)],
            check=True,
        )
    else:
        print(f"  [edit] Merged {len(clip_paths)} scenes with smooth xfade slide/dissolve transitions ({xfade_dur:.2f}s).")


def render_reel(category: str, script: dict) -> None:
    scenes = script["scenes"]
    animation_style = pick_animation_style(category, script.get("animation_style", ""))
    sound_mood = pick_sound_mood(category, script.get("sound_mood", ""))
    print(f"  [style] animation_style={animation_style} | sound_mood={sound_mood} | scenes={len(scenes)}")

    # Lock ONE cohesive 2D flat vector explainer style across all scenes (matches @anuragsir__ reference!)
    art_style = LOCKED_ART_STYLE
    characters = script.get("characters", {}) or {}
    title = script.get("title") or script.get("topic") or "Divine Story"
    display_title = (script.get("title_hinglish") or title).strip()
    location_badge = (script.get("location_badge") or "").strip()

    temp_dir = Path("temp")
    temp_dir.mkdir(parents=True, exist_ok=True)

    # 1. Generate consistent, emotionally expressive, studio-warm Hindi voiceovers for all scenes
    voice_paths, voice_engine = synthesize_story_voices(
        scenes=scenes,
        temp_dir=temp_dir,
        elevenlabs_api_key=ELEVENLABS_API_KEY,
        elevenlabs_voice_id=ELEVENLABS_VOICE_ID,
        gemini_api_key=GEMINI_API_KEY,
        edge_voice=os.environ.get("EDGE_TTS_VOICE", "hi-IN-MadhurNeural"),
    )
    print(f"  [voice] Engine used: {voice_engine}")

    # 2. Pre-generate dedicated solo character reference sheets so faces/crowns/arms NEVER change across scenes!
    char_anchors: dict[str, Path] = _generate_character_anchors(characters, scenes, art_style, temp_dir)
    if char_anchors:
        print(f"  [char_sheet] Locked {len(char_anchors)} canonical character(s): {list(char_anchors.keys())}")

    # 3. Mix SFX, Whisper-align captions & generate richly detailed character-locked scenes
    raw_audios: list[SceneAudio] = []
    mixed_audio_paths: list[Path] = []
    image_paths: list[Path | None] = []
    is_procedural_flags: list[bool] = []
    style_anchor_path: Path | None = None
    valid_motions = ("zoom_in", "zoom_out", "pan_up", "pan_down")

    for i, (sc, voice_p) in enumerate(zip(scenes, voice_paths)):
        print(f"[scene {i + 1}/{len(scenes)}] Generating richly detailed character-locked 2D scene (emotion={sc.get('emotion', 'dramatic')})...")
        mixed_p = temp_dir / f"audio_{i:02d}.mp3"
        img_p = temp_dir / f"img_{i:02d}.png"

        dur = get_duration(voice_p) + 0.46
        _mix_scene_audio(voice_p, mixed_p, dur, i, sound_mood)

        clean_text = strip_audio_tags(sc["narration"])
        caption_hinglish = strip_audio_tags(sc.get("caption_hinglish") or "") or clean_text
        segs = sc.get("dialogue_segments")
        if isinstance(segs, list) and any(str(s.get("voice_role", "narrator")).lower() != "narrator" for s in segs):
            joined_hi = " ".join(strip_audio_tags(str(s.get("text", ""))) for s in segs if str(s.get("text", "")).strip())
            joined_hg = " ".join(strip_audio_tags(str(s.get("text_hinglish") or s.get("text") or "")) for s in segs if str(s.get("text_hinglish") or s.get("text") or "").strip())
            if joined_hi:
                clean_text = joined_hi
            if joined_hg:
                caption_hinglish = joined_hg
        key_label = strip_audio_tags(str(sc.get("key_label") or "")).strip()
        word_timings = align_scene_captions_whisper(voice_p, caption_hinglish, dur)
        raw_audios.append(
            SceneAudio(
                index=i,
                audio_path=mixed_p,
                duration=dur,
                text=clean_text,
                caption_text=caption_hinglish,
                key_label=key_label,
                word_timings=word_timings,
            )
        )
        mixed_audio_paths.append(mixed_p)

        char_names = [str(n).strip() for n in (sc.get("characters_in_scene") or []) if str(n).strip()]
        char_details = "; ".join(f"{name}: {characters[name]}" for name in char_names if name in characters)
        scene_prompt = str(
            sc.get("image_prompt")
            or sc.get("caption_hinglish")
            or sc.get("narration")
            or "Epic richly detailed Indian Hindu mythology storytelling scene with radiant divine characters"
        ).strip()

        # STRICT per-character anchor locking with explicit reference-slot mapping!
        ref_paths: list[Path] = []
        ref_labels: list[str] = []
        for name in char_names:
            anchor = char_anchors.get(name)
            if anchor is not None and anchor not in ref_paths:
                ref_paths.append(anchor)
                ref_labels.append(f"Reference image {len(ref_paths)} = EXACT canonical appearance of {name}")
            if len(ref_paths) >= 2:
                break

        ref_map_txt = (" (" + "; ".join(ref_labels) + "). ") if ref_labels else " "
        final_prompt = (
            f"Characters strictly present:{ref_map_txt}{char_details}. Exact richly detailed 3-layer scene: {scene_prompt}"
            if char_details
            else scene_prompt
        )

        got_ai = generate_ai_image(
            final_prompt,
            art_style,
            img_p,
            seed=1000 + i * 73,
            ref_paths=ref_paths,
            prefer_quality=(i == 0 and not ref_paths),
        )
        if got_ai:
            image_paths.append(img_p)
            is_procedural_flags.append(False)
            if style_anchor_path is None:
                style_anchor_path = img_p
            # Cache anchor ONLY when a scene clearly centers on 1 character (prevents multi-char mix-ups!)
            if len(char_names) == 1:
                char_anchors.setdefault(char_names[0], img_p)
        else:
            print(f"[scene {i + 1}/{len(scenes)}] Using live cosmic 2.5D VFX backdrop.")
            image_paths.append(None)
            is_procedural_flags.append(True)

    ai_image_count = sum(1 for p in image_paths if p is not None)
    print(f"  [visuals] Real AI character scenes generated: {ai_image_count}/{len(scenes)}")
    if ai_image_count == 0:
        raise RuntimeError(
            "All AI image generators (Cloudflare FLUX + FREE HF ZeroGPU Spaces) failed — "
            "aborting instead of posting an empty mandala-only reel!"
        )

    total_duration = sum(sa.duration for sa in raw_audios)

    # 2. Render clips: real AI moving-character video (fal.ai if FAL_KEY set, else FREE HF ZeroGPU via HF_TOKEN)
    #    with seamless automatic fallback to 2.5D Live-VFX on remaining or failed scenes.
    has_i2v = bool(FAL_KEY or HF_TOKEN)
    ai_scenes = choose_ai_video_scenes(len(scenes), AI_VIDEO_MODE, has_i2v)
    if ai_scenes:
        provider_desc = f"fal.ai ({FAL_VIDEO_MODEL})" if FAL_KEY else "FREE HF ZeroGPU (LTX-Video)"
        print(f"  [ai_video] mode={AI_VIDEO_MODE} | provider={provider_desc} | animating scenes={sorted(i + 1 for i in ai_scenes)}")
    else:
        print(f"  [ai_video] Disabled (no FAL_KEY/HF_TOKEN or AI_VIDEO_MODE={AI_VIDEO_MODE}) — using 2.5D Live-VFX for all scenes.")

    clip_paths: list[Path] = []
    scene_starts: list[float] = []
    cursor = 0.0
    for i, (sc, img_p, is_proc, sa) in enumerate(zip(scenes, image_paths, is_procedural_flags, raw_audios)):
        clip_p = temp_dir / f"clip_{i:02d}.mp4"
        motion = sc.get("motion", valid_motions[i % len(valid_motions)])
        if motion not in valid_motions:
            motion = valid_motions[i % len(valid_motions)]

        clip_dur = sa.duration + (XFADE_DUR if i < len(scenes) - 1 else 0.0)
        rendered_ai = False
        if i in ai_scenes and img_p is not None and not is_proc:
            clip_prompt = str(
                sc.get("image_prompt")
                or sc.get("caption_hinglish")
                or sc.get("narration")
                or "Indian mythological scene"
            ).strip()
            rendered_ai = generate_ai_video_clip(
                image_path=img_p,
                prompt=clip_prompt,
                fal_key=FAL_KEY,
                model_id=FAL_VIDEO_MODEL,
                category=category,
                duration=clip_dur,
                start_offset=cursor,
                total_duration=total_duration,
                out_clip=clip_p,
                raw_mp4=temp_dir / f"ai_raw_{i:02d}.mp4",
                hf_token=HF_TOKEN,
                width=VIDEO_WIDTH,
                height=VIDEO_HEIGHT,
                fps=VIDEO_FPS,
            )
            if not rendered_ai:
                print(f"  [ai_video] Scene {i + 1} fell back cleanly to 2.5D Live-VFX.")

        if not rendered_ai:
            print(f"  [vfx] Rendering {animation_style} scene {i + 1}/{len(scenes)} ({sa.duration:.1f}s + pad, motion={motion})...")
            render_animated_scene_clip(
                image_path=img_p,
                is_procedural=is_proc,
                category=category,
                motion=motion,
                duration=clip_dur,
                start_offset=cursor,
                total_duration=total_duration,
                out_clip=clip_p,
                animation_style=animation_style,
                width=VIDEO_WIDTH,
                height=VIDEO_HEIGHT,
                fps=VIDEO_FPS,
                seed=211 + i * 43,
            )
        clip_paths.append(clip_p)
        scene_starts.append(cursor)
        cursor += sa.duration

    # 3. Merge animated clips with smooth xfade slide/dissolve transitions (zero audio overlap!)
    merged_video = temp_dir / "merged_video.mp4"
    _merge_clips_with_smooth_xfade(
        clip_paths=clip_paths,
        audio_durations=[sa.duration for sa in raw_audios],
        out_video=merged_video,
        animation_style=animation_style,
        xfade_dur=XFADE_DUR,
    )

    a_list = temp_dir / "audio_list.txt"
    a_list.write_text("\n".join(f"file '{p.resolve()}'" for p in mixed_audio_paths) + "\n", encoding="utf-8")
    merged_audio = temp_dir / "merged_audio.mp3"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(a_list), "-c:a", "libmp3lame", "-q:a", "2", str(merged_audio)],
        check=True,
    )

    # 4. Build reference-matched Hinglish karaoke ASS captions & bold gold+white hook title
    build_ass_subtitles(
        scene_audios=raw_audios,
        out_path=temp_dir / "captions.ass",
        font_name=SUBTITLE_FONT,
        title=display_title,
        category=category,
        badge_override=location_badge,
        width=VIDEO_WIDTH,
        height=VIDEO_HEIGHT,
    )

    # 5. Synthesize unique randomized story-matched stereo music & per-scene SFX bed
    scene_sfx = [str(sc.get("sfx_cue", "")) for sc in scenes]
    audio_seed = (int(time.time()) + sum(ord(ch) for ch in str(script.get("topic", "")))) % 99991
    story_bgm = generate_story_soundtrack(
        mood=sound_mood,
        total_duration=total_duration,
        scene_starts=scene_starts,
        scene_sfx=scene_sfx,
        out_mp3=temp_dir / "story_soundtrack.mp3",
        seed=audio_seed,
    )

    filter_complex = (
        "[0:v]ass=captions.ass[vout];"
        "[2:a]volume=0.32,apad[bgm];"
        "[1:a]volume=1.0[vo];"
        "[vo][bgm]amix=inputs=2:duration=first:normalize=0[aout]"
    )
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(merged_video.resolve()),
            "-i", str(merged_audio.resolve()),
            "-i", str(story_bgm.resolve()),
            "-filter_complex", filter_complex,
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.1",
            "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(VIDEO_FPS),
            "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
            "-movflags", "+faststart", "-shortest",
            str(OUT_VIDEO.resolve()),
        ],
        cwd=str(temp_dir),
        check=True,
    )
    print(f"[done] Animated Reel ({animation_style} / {sound_mood}) saved to {OUT_VIDEO} ({total_duration:.1f}s)")


def main() -> None:
    category = pick_next_category()
    print(f"[1/4] Selected category: {category}")
    script = generate_script(category)
    print(f"[2/4] Topic: {script['topic']} | Title: {script.get('title', '')}")

    print("[3/4] Rendering 2.5D Live-VFX animated reel...")
    render_reel(category, script)

    OUT_CAPTION.write_text(script["caption"].strip() + "\n", encoding="utf-8")
    if not DRY_RUN:
        save_used_topic(script["topic"], category)
        save_story_memory(script, category)
        print("[4/4] Saved topic, category_state.json & story_memory.json")
    else:
        print("[4/4] DRY_RUN=true — skipping used_topics.txt & story_memory.json update.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        raise
