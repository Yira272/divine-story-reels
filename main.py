import os, json, time, random, asyncio, requests, edge_tts
from PIL import Image, ImageDraw, ImageFont
from moviepy.editor import AudioFileClip, ImageClip, concatenate_videoclips

API_KEY = os.environ["GEMINI_API_KEY"].strip()
IG_USER_ID = os.environ["IG_USER_ID"].strip()
IG_TOKEN = os.environ["IG_ACCESS_TOKEN"].strip()

topics = [
    "Bal Krishna childhood leela and makhan chori",
    "Lord Ganesha wisdom and parents devotion",
    "Hanuman ji devotion and Sanjeevani parvat",
    "Lord Shiva and Parvati sacred katha",
    "Ramayana inspiring lesson of dharma",
    "Mahabharata Krishna life lesson",
    "Krishna and Sudama true friendship",
    "Bhakt Prahlad unshakeable faith"
]
chosen_topic = random.choice(topics)

# 1. Auto-detect active Groq model & generate story
headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json"
}

models_res = requests.get("https://api.groq.com/openai/v1/models", headers=headers).json()
all_models = [m["id"] for m in models_res.get("data", [])]
skip_words = ("whisper", "guard", "tts", "playai", "embed", "moderation", "orpheus", "safeguard")
chat_models = [m for m in all_models if not any(w in m.lower() for w in skip_words)]

def model_priority(name):
    n = name.lower()
    if "70b" in n: return 0
    if "32b" in n or "gpt-oss" in n: return 1
    if "llama" in n or "qwen" in n: return 2
    return 3

chat_models.sort(key=model_priority)
if not chat_models:
    raise RuntimeError(f"No active Groq text models found: {models_res}")

prompt = f"""Create a viral 22-second Hindu spiritual story Reel about: {chosen_topic}.
Write in simple Hinglish using ONLY English letters (no Hindi Devanagari script, no emojis inside hook_title or scene text).
Return ONLY valid JSON (no markdown, no extra text) with these exact keys:
"hook_title": "3 to 4 word high-curiosity uppercase title for top of video (e.g. KRISHNA KA YE RAHASYA, GANESH JI KI BUDDHI, HANUMAN JI KI SHAKTI)",
"caption": "viral Instagram caption starting with the hook title, 2 short lines about the story, a call-to-action like 'Comment Radhe Radhe & Share', and 5 trending hashtags like #krishna #ganesha #sanatandharma #hindistories #spiritualreels",
"scenes": [
  {{"text": "short 6-8 word storytelling line", "emoji_hex": "1fab7"}}
]
Give exactly 4 scenes (Curiosity Hook, Story Moment, Turning Point, Divine Moral).
Use ONLY valid lowercase Twemoji hex codes from this list: 1fab7, 1f549, 1f418, 1f99a, 1f3b6, 1f525, 2728, 1f64f, 1f319, 2600, 1f451, 1f3f9, 1f412, 1f4d6."""

data = None
last_err = None
for model_id in chat_models[:5]:
    print("Trying Groq model:", model_id)
    res = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers=headers,
        json={
            "model": model_id,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.8
        }
    ).json()
    if "choices" in res:
        raw_text = res["choices"][0]["message"]["content"]
        try:
            json_str = raw_text[raw_text.find("{"):raw_text.rfind("}") + 1]
            parsed = json.loads(json_str)
            if "scenes" in parsed and len(parsed["scenes"]) >= 3:
                data = parsed
                print("Success with model:", model_id)
                break
        except Exception as e:
            last_err = e
    else:
        last_err = res

if not data:
    raise RuntimeError(f"Groq story generation failed: {last_err}")

# 2. Generate Voiceover & Render 2D Animated Clips with Trending Title Banner
clips = []
try:
    font_main = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 52)
    font_hook = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 36)
except Exception:
    font_main = ImageFont.load_default()
    font_hook = ImageFont.load_default()

async def make_audio(text, path):
    communicate = edge_tts.Communicate(text, "en-IN-PrabhatNeural", rate="+5%")
    await communicate.save(path)

raw_hook = "".join(c for c in data.get("hook_title", "DIVINE KATHA") if ord(c) < 128).strip()
hook_title = (raw_hook or "DIVINE KATHA").upper()[:26]

for i, scene in enumerate(data["scenes"]):
    clean_line = "".join(c for c in scene["text"] if ord(c) < 128).strip() or "Jai Shri Krishna"
    audio_path = f"scene_{i}.mp3"
    asyncio.run(make_audio(clean_line, audio_path))
    audio_clip = AudioFileClip(audio_path)

    img = Image.new("RGB", (1080, 1920), "#120D24")
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([85, 390, 995, 1530], radius=55, fill="#1C1438", outline="#F59E0B", width=5)
    draw.rounded_rectangle([105, 410, 975, 1510], radius=45, outline="#FDE68A", width=2)

    # Top Trending Hook Title Banner
    draw.rounded_rectangle([160, 455, 920, 535], radius=25, fill="#F59E0B")
    h_box = draw.textbbox((0, 0), hook_title, font=font_hook)
    draw.text(((1080 - (h_box[2] - h_box[0])) / 2, 474), hook_title, font=font_hook, fill="#120D24")

    # Golden Halo Aura Behind 2D Icon
    draw.ellipse([380, 585, 700, 905], fill="#3B275E", outline="#F59E0B", width=4)

    hex_code = scene.get("emoji_hex", "2728").lower().strip()
    icon_url = f"https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72/{hex_code}.png"
    icon_resp = requests.get(icon_url)
    if icon_resp.status_code != 200:
        icon_resp = requests.get("https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72/2728.png")

    with open("icon.png", "wb") as f:
        f.write(icon_resp.content)
    icon = Image.open("icon.png").convert("RGBA").resize((210, 210))
    img.paste(icon, (435, 640), icon)

    words = clean_line.split()
    lines = [" ".join(words[j:j+3]) for j in range(0, len(words), 3)]
    y_text = 975
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font_main)
        w = bbox[2] - bbox[0]
        draw.text(((1080 - w) / 2, y_text), line, font=font_main, fill="#FEF3C7")
        y_text += 74

    frame_path = f"frame_{i}.png"
    img.save(frame_path)

    clip = (ImageClip(frame_path)
            .set_duration(audio_clip.duration)
            .resize(lambda t: 1 + 0.04 * t)
            .set_audio(audio_clip))
    clips.append(clip)

final_video = concatenate_videoclips(clips, method="compose")
final_video.write_videofile("reel.mp4", fps=30, codec="libx264", audio_codec="aac")

# 3. Upload MP4 to temporary public host for Instagram Graph API
with open("reel.mp4", "rb") as f:
    up = requests.post(
        "https://litterbox.catbox.moe/resources/internals/api.php",
        data={"reqtype": "fileupload", "time": "1h"},
        files={"fileToUpload": f}
    )
video_url = up.text.strip()
if not video_url.startswith("http"):
    with open("reel.mp4", "rb") as f:
        up2 = requests.post("https://tmpfiles.org/api/v1/upload", files={"file": f}).json()
    raw_u = up2["data"]["url"]
    video_url = raw_u.replace("tmpfiles.org/", "tmpfiles.org/dl/")

print("Uploaded Video URL:", video_url)

# 4. Publish to Instagram Reels
container = requests.post(
    f"https://graph.facebook.com/v21.0/{IG_USER_ID}/media",
    data={
        "media_type": "REELS",
        "video_url": video_url,
        "caption": data.get("caption", f"{hook_title} #krishna #sanatandharma #spiritualreels"),
        "access_token": IG_TOKEN
    }
).json()
print("IG Container:", container)

if "id" not in container:
    raise RuntimeError(f"Instagram upload failed: {container}")

creation_id = container["id"]
for _ in range(25):
    time.sleep(10)
    status = requests.get(
        f"https://graph.facebook.com/v21.0/{creation_id}",
        params={"fields": "status_code", "access_token": IG_TOKEN}
    ).json()
    print("IG Status:", status)
    if status.get("status_code") == "FINISHED":
        break
    if status.get("status_code") == "ERROR":
        raise RuntimeError(f"Instagram processing error: {status}")

pub = requests.post(
    f"https://graph.facebook.com/v21.0/{IG_USER_ID}/media_publish",
    data={"creation_id": creation_id, "access_token": IG_TOKEN}
).json()
print("Published Reel with Hook Title:", hook_title, pub)
