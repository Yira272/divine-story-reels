import base64
import json
import os
import subprocess
import time
import requests
from google import genai
from gtts import gTTS

# Secrets from GitHub Actions
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "").strip()
MAKE_WEBHOOK_URL = os.environ.get("MAKE_WEBHOOK_URL", "").strip()
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "").strip()

USED_TOPICS_FILE = "used_topics.txt"
OUT_VIDEO = "output.mp4"


def get_used_topics():
    if not os.path.exists(USED_TOPICS_FILE):
        return []
    with open(USED_TOPICS_FILE, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def save_used_topic(topic):
    with open(USED_TOPICS_FILE, "a", encoding="utf-8") as f:
        f.write(topic.strip() + "\n")


def generate_script():
    used = get_used_topics()
    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = f"""
Ek high-energy Indian mythological Instagram Reel script likho.
Topic koi naya ho jo is list me na ho: {used}.

Rules:
- Length: Kahani ke hisaab se natural rakho (short story = 5-6 scenes / ~20-25 sec, detailed story = 8-10 scenes / ~40-55 sec). Zabardasti lamba ya chhota mat karo.
- Language: Normal bolchal wali energetic Hinglish (Roman script me, jaise dost ko kahani suna rahe ho).
- Heavy shuddh Hindi words avoid karo. Short, punchy sentences likho.
- Pehle scene me strong hook hona chahiye (jaise: "Arjun ne aisa kya dekha ki unke hosh ud gaye?").
- Aakhiri (last) scene me story ki sikh ya interesting sawaal poochte hue viewers ko comment karne ke liye bolo (e.g., "Aapko kya lagta hai, kya Arjun ne sahi kiya? Comment me batao!").
- Instagram caption me bhi end me wahi comment-worthy question daalo.
- Art Style: Story ke mood ke hisaab se INME SE koi 1 unique visual style chuno:
  1. "Traditional Indian miniature painting, intricate gold leaf details, rich royal colors, museum art feel"
  2. "Dramatic 2D vector cartoon illustration, bold clean outlines, vibrant glowing divine aura, modern animated reel style"
  3. "Epic dark comic book graphic novel art, intense shadows, fiery lighting, cinematic Mahabharata vibe"
  4. "Madhubani & Patachitra inspired folk art, ornate patterns, earthy terracotta and deep blue tones"
  5. "Raja Ravi Varma inspired classical oil painting, warm divine lighting, realistic expressions, majestic atmosphere"
  6. "Glowing neon-mythic digital art, cosmic starfields, ethereal blue and golden energy, dramatic contrast"
- Return STRICT JSON only (no markdown fences):
{{
  "topic": "Short topic name",
  "art_style": "Exact chosen art style description from the list above",
  "caption": "Engaging Hinglish Instagram caption ending with a comment question + 5 hashtags",
  "scenes": [
    {{
      "narration": "1-2 short energetic Hinglish lines",
      "overlay": "2-4 word BOLD Hinglish hook",
      "image_prompt": "Detailed English prompt for dramatic mythological scene (do not repeat art style here)"
    }}
  ]
}}
"""
    resp = client.models.generate_content(
        model="gemini-3.5-flash-lite",

        contents=prompt,
    )
    text = resp.text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return json.loads(text.strip())


def download_ai_image(prompt, art_style, out_path):
    full_prompt = (
        f"{prompt}, {art_style}, Indian mythological art, "
        "vertical 9:16 composition, highly detailed, no text, no watermark"
    )
    url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    headers = {
        "Authorization": f"Bearer {CF_API_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {"prompt": full_prompt, "steps": 4}

    last_error = ""
    for attempt in range(3):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=120)
            if r.status_code == 200:
                b64_img = r.json().get("result", {}).get("image")
                if b64_img:
                    with open(out_path, "wb") as f:
                        f.write(base64.b64decode(b64_img))
                    return
                last_error = "No image field in Cloudflare response"
            else:
                last_error = f"{r.status_code}: {r.text[:200]}"
        except Exception as e:
            last_error = str(e)
        time.sleep(5)
    raise RuntimeError(f"Cloudflare image failed: {last_error}")


def generate_voice(text, out_path):
    if ELEVENLABS_API_KEY:
        voice_id = "pNInz6obpgDQGcFmaJgB"  # Adam (deep, punchy)
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
        headers = {
            "xi-api-key": ELEVENLABS_API_KEY,
            "Content-Type": "application/json",
        }
        payload = {
            "text": text,
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {
                "stability": 0.40,
                "similarity_boost": 0.80,
                "style": 0.60,
            },
        }
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=60)
            if r.status_code == 200:
                with open(out_path, "wb") as f:
                    f.write(r.content)
                return
        except Exception as e:
            print(f"ElevenLabs failed, using gTTS: {e}")

    tts = gTTS(text=text, lang="hi", slow=False)
    tts.save(out_path)


def get_duration(path):
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    return float(subprocess.check_output(cmd).decode().strip())


def build_scene_clip(img_path, audio_path, overlay_text, out_clip, scene_idx):
    speed = 1.08
    raw_dur = get_duration(audio_path)
    duration = (raw_dur / speed) + 0.15
    frames = int(duration * 25) + 5

    # Har scene par alag dynamic camera motion (Keyframing feel)
    motions = [
        f"zoompan=z='min(zoom+0.0020,1.22)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=25",
        f"zoompan=z='if(lte(zoom,1.0),1.20,max(1.001,zoom-0.0018))':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=25",
        f"zoompan=z='1.15':d={frames}:x='(iw-iw/zoom)*on/{frames}':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=25",
    ]
    motion_filter = motions[scene_idx % len(motions)]
    safe_text = overlay_text.replace("'", "").replace(":", "").upper()

    vf = (
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        f"{motion_filter},"
        "eq=contrast=1.12:saturation=1.22,"
        "fade=t=in:st=0:d=0.18,"
        f"drawtext=text='{safe_text}':fontcolor=yellow:fontsize=70:"
        "borderw=5:bordercolor=black:box=1:boxcolor=black@0.45:boxborderw=18:"
        "x=(w-text_w)/2:y=h-420"
    )

    sfx_path = "assets/boom.mp3" if scene_idx == 0 else "assets/whoosh.mp3"
    if os.path.exists(sfx_path):
        cmd = [
            "ffmpeg", "-y",
            "-loop", "1", "-i", img_path,
            "-i", audio_path,
            "-i", sfx_path,
            "-filter_complex",
            f"[0:v]{vf}[v];"
            f"[1:a]atempo={speed},equalizer=f=120:width_type=h:width=100:g=4,loudnorm,volume=1.3[vo];"
            f"[2:a]volume=0.45[sfx];"
            f"[vo][sfx]amix=inputs=2:duration=first:dropout_transition=0[a]",
            "-map", "[v]", "-map", "[a]",
            "-t", str(duration),
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            out_clip,
        ]
    else:
        cmd = [
            "ffmpeg", "-y",
            "-loop", "1", "-i", img_path,
            "-i", audio_path,
            "-vf", vf,
            "-af", f"atempo={speed},equalizer=f=120:width_type=h:width=100:g=4,loudnorm,volume=1.3",
            "-t", str(duration),
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            out_clip,
        ]
    subprocess.run(cmd, check=True)


def render_reel(scenes, art_style):
    os.makedirs("temp", exist_ok=True)
    clips = []

    for i, sc in enumerate(scenes):
        print(f"Building scene {i + 1}/{len(scenes)}...")
        img_p = f"temp/img_{i}.png"
        aud_p = f"temp/aud_{i}.mp3"
        clip_p = f"temp/clip_{i}.mp4"

        download_ai_image(sc["image_prompt"], art_style, img_p)
        generate_voice(sc["narration"], aud_p)
        build_scene_clip(img_p, aud_p, sc["overlay"], clip_p, i)
        clips.append(clip_p)

    with open("temp/concat.txt", "w", encoding="utf-8") as f:
        for c in clips:
            f.write(f"file '{os.path.abspath(c)}'\n")

    merged = "temp/merged.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "temp/concat.txt", "-c", "copy", merged],
        check=True,
    )

    if os.path.exists("assets/bgm.mp3"):
        total_dur = get_duration(merged)
        fade_start = max(0, total_dur - 1.5)
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-i", merged,
                    "-stream_loop", "-1", "-i", "assets/bgm.mp3",
                    "-t", str(total_dur),
                    "-filter_complex",
                    f"[1:a]volume=0.16,afade=t=out:st={fade_start}:d=1.5[bgm];"
                    "[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=0[a]",
                    "-map", "0:v:0", "-map", "[a]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    OUT_VIDEO,
                ],
                check=True,
            )
        except Exception as e:
            print(f"BGM mix failed ({e}), saving video without BGM")
            os.replace(merged, OUT_VIDEO)
    else:
        os.replace(merged, OUT_VIDEO)


def main():
    script = generate_script()
    art_style = script.get(
        "art_style",
        "Dramatic 2D vector cartoon illustration, bold clean outlines, vibrant glowing divine aura",
    )
    print("Topic:", script["topic"])
    print("Art Style:", art_style)

    render_reel(script["scenes"], art_style)
    save_used_topic(script["topic"])

    with open("caption.txt", "w", encoding="utf-8") as f:
        f.write(script["caption"])
    print("Done! Saved", OUT_VIDEO, "and caption.txt")


if __name__ == "__main__":
    main()
