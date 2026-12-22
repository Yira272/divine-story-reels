import asyncio
import json
import os
import subprocess
from google import genai
from gtts import gTTS
from playwright.async_api import async_playwright
import requests

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
MAKE_WEBHOOK_URL = os.environ["MAKE_WEBHOOK_URL"]
TOPICS_FILE = "used_topics.json"

def load_used_topics():
    if os.path.exists(TOPICS_FILE):
        with open(TOPICS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []

def save_used_topics(topics):
    with open(TOPICS_FILE, "w", encoding="utf-8") as f:
        json.dump(topics, f, ensure_ascii=False, indent=2)

def generate_story():
    used = load_used_topics()
    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = f"""
    Create a short 25-30 second Hindi mythological story for an Instagram Reel (like Shani Dev, Mahadev, Surya Dev, Narayan, Krishna, Hanuman, Devi).
    Avoid these already used topics: {used}
    Return ONLY valid JSON in this exact format:
    {{
      "topic": "Short English topic title",
      "caption": "Engaging Hindi Instagram caption with 5 relevant hashtags",
      "scenes": [
        {{
          "narration": "Hindi sentence to speak",
          "overlay": "2-4 word Hindi text",
          "character": "shani",
          "background": "night_saturn"
        }},
        {{
          "narration": "Hindi sentence to speak",
          "overlay": "2-4 word Hindi text",
          "character": "mahadev",
          "background": "kailash"
        }},
        {{
          "narration": "Hindi sentence to speak",
          "overlay": "2-4 word Hindi text",
          "character": "surya",
          "background": "palace"
        }},
        {{
          "narration": "Hindi sentence to speak",
          "overlay": "2-4 word Hindi text",
          "character": "krishna",
          "background": "cosmic"
        }}
      ]
    }}
    Allowed characters: shani, mahadev, surya, krishna, devi, hanuman.
    Allowed backgrounds: night_saturn, kailash, palace, desert, forest, cosmic.
    Choose a UNIQUE character/background combo matching each scene.
    """
    resp = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
    )
    text = resp.text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    data = json.loads(text)
    used.append(data["topic"])
    save_used_topics(used)
    return data

def get_background_svg(bg):
    bgs = {
        "night_saturn": """
          <rect width="1080" height="1920" fill="url(#nightGrad)"/>
          <ellipse cx="820" cy="360" rx="220" ry="42" fill="none" stroke="#ffd54f" stroke-width="18" opacity="0.55" transform="rotate(-18 820 360)"/>
          <circle cx="820" cy="360" r="105" fill="#d7a86e"/>
          <circle cx="190" cy="240" r="5" fill="#fff"/><circle cx="340" cy="180" r="4" fill="#fff"/>
          <circle cx="520" cy="300" r="6" fill="#fff"/><circle cx="940" cy="600" r="4" fill="#fff"/>
          <circle cx="140" cy="520" r="5" fill="#fff"/><circle cx="670" cy="190" r="3" fill="#fff"/>
          <path d="M0 1560 Q270 1420 540 1540 T1080 1500 V1920 H0 Z" fill="#0d1326"/>
          <defs><linearGradient id="nightGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#050816"/><stop offset="65%" stop-color="#141e3c"/><stop offset="100%" stop-color="#090c1a"/>
          </linearGradient></defs>
        """,
        "kailash": """
          <rect width="1080" height="1920" fill="url(#kailashGrad)"/>
          <circle cx="540" cy="420" r="240" fill="#80deea" opacity="0.18"/>
          <polygon points="0,1620 360,820 720,1620" fill="#1e3148"/>
          <polygon points="360,820 265,1030 455,1030" fill="#dceefb"/>
          <polygon points="380,1660 760,900 1120,1660" fill="#162436"/>
          <polygon points="760,900 675,1080 845,1080" fill="#cbe5f8"/>
          <path d="M0 1600 Q540 1480 1080 1600 V1920 H0 Z" fill="#0f1b2b"/>
          <defs><linearGradient id="kailashGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#0b192c"/><stop offset="60%" stop-color="#284b63"/><stop offset="100%" stop-color="#122233"/>
          </linearGradient></defs>
        """,
        "palace": """
          <rect width="1080" height="1920" fill="url(#palaceGrad)"/>
          <circle cx="540" cy="520" r="340" fill="#ffb300" opacity="0.22"/>
          <rect x="70" y="260" width="90" height="1360" fill="#4e2a14"/>
          <rect x="920" y="260" width="90" height="1360" fill="#4e2a14"/>
          <path d="M160 260 Q540 60 920 260 L920 420 Q540 220 160 420 Z" fill="#8c4a1d"/>
          <rect x="0" y="1560" width="1080" height="360" fill="#3a1c0b"/>
          <defs><linearGradient id="palaceGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#2b1105"/><stop offset="55%" stop-color="#7a3210"/><stop offset="100%" stop-color="#2b1105"/>
          </linearGradient></defs>
        """,
        "desert": """
          <rect width="1080" height="1920" fill="url(#desertGrad)"/>
          <circle cx="540" cy="480" r="190" fill="#ffd54f"/>
          <path d="M0 1320 Q280 1180 560 1340 T1080 1280 V1920 H0 Z" fill="#c66b27"/>
          <path d="M0 1520 Q360 1420 720 1560 T1080 1480 V1920 H0 Z" fill="#8e3f14"/>
          <defs><linearGradient id="desertGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#ff6f00"/><stop offset="55%" stop-color="#ffca28"/><stop offset="100%" stop-color="#6d2d0c"/>
          </linearGradient></defs>
        """,
        "forest": """
          <rect width="1080" height="1920" fill="url(#forestGrad)"/>
          <circle cx="540" cy="390" r="220" fill="#a5d6a7" opacity="0.22"/>
          <rect x="90" y="500" width="55" height="1180" fill="#1b3b24"/>
          <rect x="920" y="450" width="60" height="1230" fill="#1b3b24"/>
          <circle cx="120" cy="520" r="190" fill="#1b5e20"/>
          <circle cx="950" cy="480" r="210" fill="#1b5e20"/>
          <path d="M0 1560 Q540 1460 1080 1560 V1920 H0 Z" fill="#0d2614"/>
          <defs><linearGradient id="forestGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#071f13"/><stop offset="65%" stop-color="#1e4d2b"/><stop offset="100%" stop-color="#0a1f10"/>
          </linearGradient></defs>
        """,
        "cosmic": """
          <rect width="1080" height="1920" fill="url(#cosmicGrad)"/>
          <circle cx="540" cy="700" r="380" fill="#ab47bc" opacity="0.28"/>
          <circle cx="540" cy="700" r="260" fill="none" stroke="#ffd54f" stroke-width="5" opacity="0.5"/>
          <circle cx="220" cy="310" r="5" fill="#fff"/><circle cx="840" cy="280" r="6" fill="#fff"/>
          <circle cx="180" cy="960" r="4" fill="#fff"/><circle cx="900" cy="880" r="5" fill="#fff"/>
          <circle cx="540" cy="210" r="6" fill="#ffd54f"/><circle cx="710" cy="490" r="4" fill="#fff"/>
          <defs><linearGradient id="cosmicGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#090014"/><stop offset="55%" stop-color="#2c0b47"/><stop offset="100%" stop-color="#090014"/>
          </linearGradient></defs>
        """,
    }
    return bgs.get(bg, bgs["cosmic"])

def get_character_svg(char):
    # Clean 2D vector characters with crown, tilak, robe & aura
    styles = {
        "shani":    {"skin": "#2b3252", "robe": "#11162a", "aura": "#4fc3f7", "crown": "#ffd54f", "tilak": "#e1f5fe"},
        "mahadev":  {"skin": "#7fb3d5", "robe": "#c86d2d", "aura": "#80deea", "crown": "#3e2723", "tilak": "#ffffff"},
        "surya":    {"skin": "#e59866", "robe": "#d84315", "aura": "#ffb300", "crown": "#ffe082", "tilak": "#ff3d00"},
        "krishna":  {"skin": "#4a90d9", "robe": "#f4b400", "aura": "#ffd54f", "crown": "#ffca28", "tilak": "#fff3e0"},
        "devi":     {"skin": "#f0b27a", "robe": "#b71c1c", "aura": "#ff8a65", "crown": "#ffd54f", "tilak": "#ff1744"},
        "hanuman":  {"skin": "#e67e22", "robe": "#d32f2f", "aura": "#ff9800", "crown": "#ffd54f", "tilak": "#fff8e1"},
    }
    s = styles.get(char, styles["shani"])
    return f"""
      <g transform="translate(540, 860)">
        <circle cx="0" cy="-120" r="210" fill="{s['aura']}" opacity="0.28"/>
        <circle cx="0" cy="-120" r="165" fill="none" stroke="{s['aura']}" stroke-width="5" opacity="0.65"/>
        <!-- Body / Robe -->
        <path d="M-150 430 L-120 90 Q0 -10 120 90 L150 430 Z" fill="{s['robe']}" stroke="#00000055" stroke-width="6"/>
        <path d="M-75 75 Q0 185 75 75" fill="none" stroke="{s['crown']}" stroke-width="14" stroke-linecap="round"/>
        <!-- Neck & Face -->
        <rect x="-32" y="-10" width="64" height="80" rx="20" fill="{s['skin']}"/>
        <ellipse cx="0" cy="-105" rx="88" ry="105" fill="{s['skin']}" stroke="#00000044" stroke-width="5"/>
        <!-- Eyes & Tilak -->
        <ellipse cx="-32" cy="-110" rx="11" ry="7" fill="#111"/>
        <ellipse cx="32" cy="-110" rx="11" ry="7" fill="#111"/>
        <path d="M0 -155 L0 -128" stroke="{s['tilak']}" stroke-width="9" stroke-linecap="round"/>
        <circle cx="0" cy="-128" r="5" fill="#ff3d00"/>
        <path d="M-24 -65 Q0 -50 24 -65" fill="none" stroke="#111" stroke-width="5" stroke-linecap="round"/>
        <!-- Crown / Mukut -->
        <path d="M-82 -168 L-60 -265 L0 -305 L60 -265 L82 -168 Z" fill="{s['crown']}" stroke="#00000044" stroke-width="5"/>
        <circle cx="0" cy="-220" r="14" fill="#ff3d00"/>
      </g>
    """

def build_scene_html(overlay, character, background):
    bg_svg = get_background_svg(background)
    char_svg = get_character_svg(character)
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8" />
      <style>
        body {{
          margin: 0; width: 1080px; height: 1920px; overflow: hidden;
          font-family: 'Noto Sans Devanagari', sans-serif; background: #000;
        }}
        .label {{
          position: absolute; bottom: 260px; left: 50%; transform: translateX(-50%);
          width: 880px; text-align: center; color: #ffffff;
          font-size: 68px; font-weight: 800; line-height: 1.3;
          background: rgba(0,0,0,0.52); padding: 26px 40px; border-radius: 28px;
          border: 3px solid rgba(255,213,79,0.55);
          text-shadow: 0 4px 18px rgba(0,0,0,0.9);
        }}
      </style>
    </head>
    <body>
      <svg width="1080" height="1920" viewBox="0 0 1080 1920" xmlns="[http://www.w3.org/2000/svg](http://www.w3.org/2000/svg)">
        {bg_svg}
        {char_svg}
      </svg>
      <div class="label">{overlay}</div>
    </body>
    </html>
    """

async def render_assets(story):
    os.makedirs("build", exist_ok=True)
    clips = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1080, "height": 1920})

        for i, scene in enumerate(story["scenes"]):
            img_path = f"build/scene_{i}.png"
            raw_audio = f"build/raw_{i}.mp3"
            audio_path = f"build/scene_{i}.mp3"
            clip_path = f"build/clip_{i}.mp4"

            html = build_scene_html(
                scene["overlay"],
                scene.get("character", "shani"),
                scene.get("background", "cosmic"),
            )
            await page.set_content(html)
            await page.screenshot(path=img_path)

            # Generate voiceover & deepen pitch slightly for dramatic narration
            tts = gTTS(text=scene["narration"], lang="hi", slow=False)
            tts.save(raw_audio)
            subprocess.run([
                "ffmpeg", "-y", "-i", raw_audio,
                "-af", "asetrate=24000*0.88,aresample=24000,atempo=1.18",
                audio_path
            ], check=True)

            # Smooth slow zoom-in effect
            subprocess.run([
                "ffmpeg", "-y",
                "-loop", "1", "-i", img_path,
                "-i", audio_path,
                "-vf", "zoompan=z='min(zoom+0.0012,1.15)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920",
                "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k",
                "-shortest", "-movflags", "+faststart",
                clip_path
            ], check=True)
            clips.append(clip_path)

        await browser.close()

    with open("build/concat.txt", "w") as f:
        for c in clips:
            f.write(f"file '{os.path.abspath(c)}'\n")

    merged = "build/merged.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", "build/concat.txt",
        "-c", "copy", "-movflags", "+faststart",
        merged
    ], check=True)

    output_mp4 = "output.mp4"
    if os.path.exists("bgm.mp3"):
        # Mix background music quietly under narration if repo contains bgm.mp3
        subprocess.run([
            "ffmpeg", "-y", "-i", merged, "-stream_loop", "-1", "-i", "bgm.mp3",
            "-filter_complex", "[1:a]volume=0.18[bgm];[0:a][bgm]amix=inputs=2:duration=first[aout]",
            "-map", "0:v", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            output_mp4
        ], check=True)
    else:
        os.replace(merged, output_mp4)

    return output_mp4

def send_to_make(video_url, caption):
    payload = {"video_url": video_url, "caption": caption}
    r = requests.post(MAKE_WEBHOOK_URL, json=payload, timeout=30)
    print("Make webhook status:", r.status_code, r.text)
    r.raise_for_status()

async def main():
    story = generate_story()
    print("Generated topic:", story["topic"])
    await render_assets(story)
    with open("caption.txt", "w", encoding="utf-8") as f:
        f.write(story["caption"])

if __name__ == "__main__":
    asyncio.run(main())
