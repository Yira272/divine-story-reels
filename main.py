import json
import os
import subprocess
import urllib.parse
import requests
from google import genai
from gtts import gTTS

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "").strip()
ELEVENLABS_VOICE_ID = os.environ.get("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB").strip()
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
    Write an intensely gripping, authentic 45 to 60 second Hindi mythological storytelling script for an Instagram Reel.
    STRICT RULES:
    - Pick a REAL, lesser-known or powerful incident directly from authentic Hindu scriptures (Shiv Puran, Mahabharat, Valmiki Ramayan, Srimad Bhagavatam, Vishnu Puran, Surya Puran, Skanda Puran, or Garuda Puran).
    - Scene 1 MUST be a shocking 3-second hook (a suspenseful question or dramatic statement that stops people from scrolling).
    - Do NOT invent fake stories. Mention the scripture name accurately in the narration and caption.
    - Avoid these already used topics: {used}
    - Total spoken narration across all scenes should be around 115 to 140 Hindi words so the reel naturally runs 45–60 seconds.
    - The Instagram "caption" MUST be written in ENGLISH (clean, engaging English summarizing the story & its life lesson, mentioning the Granth name, and ending with 5 relevant hashtags).

    Return ONLY valid JSON in this exact format:
    {{
      "topic": "Short English topic title with scripture name",
      "scripture": "Name of the Granth in English",
      "caption": "Engaging ENGLISH Instagram caption summarizing the lesson from the Granth with 5 relevant hashtags",
      "scenes": [
        {{
          "narration": "1-2 powerful Hindi sentences to speak (around 15-18 words)",
          "overlay": "2-4 word Hindi label",
          "image_prompt": "Detailed English prompt for 2D vector mythological cartoon art, rich glowing background, dramatic lighting, no text"
        }}
      ]
    }}
    Include 7 or 8 scenes. Make every image_prompt visually unique (different camera angle, pose, lighting, and background).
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

def download_ai_image(prompt, out_path, seed):
    import base64
    import time

    full_prompt = (
        f"{prompt}, 2d vector cartoon illustration style, Indian mythological art, "
        "clean bold outlines, vibrant glowing aura, vertical 9:16 composition, no text"
    )
    account_id = os.environ.get("CF_ACCOUNT_ID", "").strip()
    api_token = os.environ.get("CF_API_TOKEN", "").strip()
    if not account_id or not api_token:
        raise RuntimeError("CF_ACCOUNT_ID or CF_API_TOKEN secret is missing in GitHub Actions")

    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }
    payload = {
        "prompt": full_prompt,
        "steps": 4,
    }

    last_error = ""
    for attempt in range(3):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=120)
            if r.status_code == 200:
                data = r.json()
                b64_img = data.get("result", {}).get("image")
                if b64_img:
                    with open(out_path, "wb") as f:
                        f.write(base64.b64decode(b64_img))
                    print("Image generated successfully using Cloudflare FLUX.1-schnell")
                    return
                last_error = f"No image in response: {str(data)[:200]}"
            else:
                last_error = f"{r.status_code}: {r.text[:200]}"
            print(f"CF attempt {attempt + 1} failed: {last_error}")
        except Exception as e:
            last_error = str(e)
            print(f"CF error (attempt {attempt + 1}): {e}")
        time.sleep(6)

    raise RuntimeError(f"Could not generate AI image from Cloudflare. Last error: {last_error}")

def generate_voiceover(text, raw_audio, voice_path):
    if ELEVENLABS_API_KEY:
        try:
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}"
            headers = {
                "Accept": "audio/mpeg",
                "Content-Type": "application/json",
                "xi-api-key": ELEVENLABS_API_KEY,
            }
            payload = {
                "text": text,
                "model_id": "eleven_multilingual_v2",
                "voice_settings": {
                    "stability": 0.45,
                    "similarity_boost": 0.80,
                    "style": 0.35,
                    "use_speaker_boost": True
                }
            }
            r = requests.post(url, json=payload, headers=headers, timeout=60)
            if r.status_code == 200:
                with open(raw_audio, "wb") as f:
                    f.write(r.content)
                # Slight bass boost & normalization for cinematic narrator punch
                subprocess.run([
                    "ffmpeg", "-y", "-i", raw_audio,
                    "-af", "bass=g=4:f=110,loudnorm",
                    voice_path
                ], check=True)
                return
            else:
                print(f"ElevenLabs error {r.status_code}, falling back to gTTS:", r.text)
        except Exception as e:
            print("ElevenLabs failed, falling back to gTTS:", e)

    # Fallback: gTTS with deeper pitch & subtle bass boost
    tts = gTTS(text=text, lang="hi", slow=False)
    tts.save(raw_audio)
    subprocess.run([
        "ffmpeg", "-y", "-i", raw_audio,
        "-af", "asetrate=24000*0.84,aresample=24000,atempo=1.19,bass=g=5:f=110",
        voice_path
    ], check=True)

def get_audio_duration(audio_path):
    res = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", audio_path
    ], capture_output=True, text=True, check=True)
    return float(res.stdout.strip())

def make_scene_sfx(out_sfx):
    subprocess.run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "aevalsrc='0.35*sin(2*PI*(85-55*t)*t)*exp(-4.5*t)':d=0.6:s=24000",
        out_sfx
    ], check=True)

def get_motion_filter(index, frames):
    mode = index % 4
    if mode == 0:
        return f"zoompan=z='min(zoom+0.0014,1.20)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"
    elif mode == 1:
        return f"zoompan=z='if(lte(on,1),1.20,max(zoom-0.0014,1.0))':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"
    elif mode == 2:
        return f"zoompan=z='1.15':d={frames}:x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"
    else:
        return f"zoompan=z='1.15':d={frames}:x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"

def render_reel(story):
    os.makedirs("build", exist_ok=True)
    clips = []
    sfx_path = "build/impact.wav"
    make_scene_sfx(sfx_path)

    for i, scene in enumerate(story["scenes"]):
        img_path = f"build/scene_{i}.jpg"
        raw_audio = f"build/raw_{i}.mp3"
        voice_path = f"build/voice_{i}.mp3"
        audio_path = f"build/scene_{i}.aac"
        clip_path = f"build/clip_{i}.mp4"

        download_ai_image(scene["image_prompt"], img_path, seed=300 + i * 13)
        generate_voiceover(scene["narration"], raw_audio, voice_path)

        subprocess.run([
            "ffmpeg", "-y", "-i", voice_path, "-i", sfx_path,
            "-filter_complex", "[0:a]volume=1.0[v];[1:a]volume=0.45[s];[v][s]amix=inputs=2:duration=first[aout]",
            "-map", "[aout]", "-c:a", "aac", "-b:a", "192k",
            audio_path
        ], check=True)

        duration = get_audio_duration(voice_path)
        frames = int(duration * 30) + 15

        overlay_text = scene["overlay"].replace("'", "").replace(":", "")
        motion_vf = get_motion_filter(i, frames)
        vf = (
            f"scale=2160x3840,"
            f"{motion_vf},"
            f"vignette=PI/4,"
            f"drawtext=fontfile=/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf:"
            f"text='{overlay_text}':fontcolor=white:fontsize=66:"
            f"borderw=4:bordercolor=black@0.85:"
            f"x=(w-text_w)/2:y=h-380:"
            f"alpha='if(lt(t,0.35),t/0.35,1)'"
        )

        subprocess.run([
            "ffmpeg", "-y",
            "-loop", "1", "-i", img_path,
            "-i", audio_path,
            "-vf", vf,
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            "-t", f"{duration:.2f}",
            "-movflags", "+faststart",
            clip_path
        ], check=True)
        clips.append(clip_path)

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

def main():
    story = generate_story()
    print("Generated topic:", story["topic"], "| Scenes:", len(story["scenes"]))
    render_reel(story)
    with open("caption.txt", "w", encoding="utf-8") as f:
        f.write(story["caption"])

if __name__ == "__main__":
    main()
