import asyncio
import json
import os
import subprocess
from google import genai
import edge_tts
from playwright.async_api import async_playwright
import requests

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
MAKE_WEBHOOK_URL = os.environ["MAKE_WEBHOOK_URL"]
GH_TOKEN = os.environ.get("GITHUB_TOKEN", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "")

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
    Create a short 25-30 second Hindi mythological story for an Instagram Reel (like Shani Dev, Mahadev, Surya Dev, Narayan, Krishna).
    Avoid these already used topics: {used}
    Return ONLY valid JSON in this exact format:
    {{
      "topic": "Short English topic title",
      "caption": "Engaging Hindi Instagram caption with 5 relevant hashtags",
      "scenes": [
        {{"narration": "Hindi sentence to speak", "overlay": "2-4 word Hindi text", "theme": "sun"}},
        {{"narration": "Hindi sentence to speak", "overlay": "2-4 word Hindi text", "theme": "moon"}},
        {{"narration": "Hindi sentence to speak", "overlay": "2-4 word Hindi text", "theme": "aura"}},
        {{"narration": "Hindi sentence to speak", "overlay": "2-4 word Hindi text", "theme": "fire"}}
      ]
    }}
    Themes allowed: sun, moon, aura, fire.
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

def build_scene_html(overlay, theme):
    palettes = {
        "sun": ("#1a0d00", "#ff9900", "#ffd54f"),
        "moon": ("#050a1e", "#4fc3f7", "#e1f5fe"),
        "aura": ("#120024", "#ab47bc", "#f3e5f5"),
        "fire": ("#1f0500", "#ff3d00", "#ffab40"),
    }
    bg, glow, accent = palettes.get(theme, palettes["sun"])
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8" />
      <style>
        body {{
          margin: 0; width: 1080px; height: 1920px;
          background: radial-gradient(circle at 50% 42%, {glow}44 0%, {bg} 65%);
          display: flex; flex-direction: column; align-items: center; justify-content: center;
          font-family: 'Noto Sans Devanagari', sans-serif; color: white; overflow: hidden;
        }}
        .orb {{
          width: 420px; height: 420px; border-radius: 50%;
          background: radial-gradient(circle, {accent} 0%, {glow} 55%, transparent 72%);
          box-shadow: 0 0 120px {glow};
          margin-bottom: 120px;
        }}
        .text {{
          font-size: 72px; font-weight: 800; text-align: center;
          padding: 0 80px; line-height: 1.35;
          text-shadow: 0 6px 30px rgba(0,0,0,0.85);
        }}
      </style>
    </head>
    <body>
      <div class="orb"></div>
      <div class="text">{overlay}</div>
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
            audio_path = f"build/scene_{i}.mp3"
            clip_path = f"build/clip_{i}.mp4"

            html = build_scene_html(scene["overlay"], scene.get("theme", "sun"))
            await page.set_content(html)
            await page.screenshot(path=img_path)

            tts = edge_tts.Communicate(
                scene["narration"],
                voice="hi-IN-MadhurNeural",
                rate="-8%",
                pitch="-4Hz"
            )
            await tts.save(audio_path)

            # Create scene clip with subtle slow zoom-in
            subprocess.run([
                "ffmpeg", "-y",
                "-loop", "1", "-i", img_path,
                "-i", audio_path,
                "-vf", "zoompan=z='min(zoom+0.0008,1.12)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920",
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

    output_mp4 = "output.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", "build/concat.txt",
        "-c", "copy", "-movflags", "+faststart",
        output_mp4
    ], check=True)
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
    # Save caption for GitHub Actions release/webhook step
    with open("caption.txt", "w", encoding="utf-8") as f:
        f.write(story["caption"])

if __name__ == "__main__":
    asyncio.run(main())
