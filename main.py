import os, json, time, random, asyncio, requests, edge_tts
from PIL import Image, ImageDraw, ImageFont
from moviepy.editor import AudioFileClip, ImageClip, concatenate_videoclips

GEMINI_KEY = os.environ["GEMINI_API_KEY"]
IG_USER_ID = os.environ["IG_USER_ID"]
IG_TOKEN = os.environ["IG_ACCESS_TOKEN"]

topics = [
    "Bal Krishna childhood leela",
    "Lord Ganesha wisdom story",
    "Hanuman ji devotion and strength",
    "Lord Shiva and Parvati katha",
    "Ramayana inspiring moment",
    "Mahabharata life lesson",
    "Krishna and Sudama friendship",
    "Bhakt Prahlad and Narasimha"
]
chosen_topic = random.choice(topics)

# 1. Generate 22-sec Hindu/Sanatan divine story in Hinglish (English letters)
prompt = f"""Create a 22-second inspiring short story about {chosen_topic} written in simple Hinglish using ONLY the English alphabet (no Hindi Devanagari script).
Return ONLY valid JSON with keys:
"caption": "devotional Instagram caption with 5 hashtags like #krishna #ganesha #sanatandharma #hindistories #spiritualreels",
"scenes": [
  {{"text": "short 6-8 word storytelling line", "emoji_hex": "1fab7"}}
]
Give exactly 4 scenes (Hook, Story Moment, Turning Point, Divine Moral).
Use ONLY valid lowercase Twemoji hex codes from this list: 1fab7, 1f549, 1f418, 1f99a, 1f3b6, 1f525, 2728, 1f64f, 1f319, 2600, 1f451, 1f3f9, 1f412, 1f4d6."""

res = requests.post(
    f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_KEY}",
    json={"contents": [{"parts": [{"text": prompt}]}]}
).json()

raw_text = res["candidates"][0]["content"]["parts"][0]["text"]
clean_json = raw_text.strip().removeprefix("```json").removesuffix("```").strip()
data = json.loads(clean_json)

# 2. Generate Voiceover & Render Devotional 2D Animated Clips
clips = []
font_main = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 52)
font_tag = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 30)

async def make_audio(text, path):
    communicate = edge_tts.Communicate(text, "en-IN-PrabhatNeural", rate="+4%")
    await communicate.save(path)

for i, scene in enumerate(data["scenes"]):
    audio_path = f"scene_{i}.mp3"
    asyncio.run(make_audio(scene["text"], audio_path))
    audio_clip = AudioFileClip(audio_path)

    # Royal Midnight-Indigo & Saffron-Gold Devotional Card
    img = Image.new("RGB", (1080, 1920), "#120D24")
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([90, 420, 990, 1500], radius=55, fill="#1C1438", outline="#F59E0B", width=5)
    draw.rounded_rectangle([110, 440, 970, 1480], radius=45, outline="#FDE68A", width=2)

    badge = "DIVINE KATHA"
    b_box = draw.textbbox((0, 0), badge, font=font_tag)
    draw.text(((1080 - (b_box[2] - b_box[0])) / 2, 485), badge, font=font_tag, fill="#FBBF24")

    # Golden Halo Aura Behind Icon
    draw.ellipse([380, 565, 700, 885], fill="#3B275E", outline="#F59E0B", width=4)

    hex_code = scene.get("emoji_hex", "2728").lower().strip()
    icon_url = f"https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72/{hex_code}.png"
    icon_resp = requests.get(icon_url)
    if icon_resp.status_code != 200:
        icon_resp = requests.get("https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72/2728.png")

    with open("icon.png", "wb") as f:
        f.write(icon_resp.content)
    icon = Image.open("icon.png").convert("RGBA").resize((210, 210))
    img.paste(icon, (435, 620), icon)

    words = scene["text"].split()
    lines = [" ".join(words[j:j+3]) for j in range(0, len(words), 3)]
    y_text = 955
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
print("Uploaded URL:", video_url)

# 4. Publish to Instagram Reels
container = requests.post(
    f"https://graph.facebook.com/v21.0/{IG_USER_ID}/media",
    data={
        "media_type": "REELS",
        "video_url": video_url,
        "caption": data["caption"],
        "access_token": IG_TOKEN
    }
).json()
print("Container response:", container)

creation_id = container["id"]
for _ in range(25):
    time.sleep(10)
    status = requests.get(
        f"https://graph.facebook.com/v21.0/{creation_id}",
        params={"fields": "status_code", "access_token": IG_TOKEN}
    ).json()
    if status.get("status_code") == "FINISHED":
        break

pub = requests.post(
    f"https://graph.facebook.com/v21.0/{IG_USER_ID}/media_publish",
    data={"creation_id": creation_id, "access_token": IG_TOKEN}
).json()
print("Published:", pub)
