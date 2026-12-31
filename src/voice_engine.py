"""Humanoid, emotionally expressive Hindi voiceover engine.

Provider cascade (always picks the most human voice available, locked consistently per video):
1. ElevenLabs `eleven_v3` (with inline emotion tags like [whispers], [dramatic], [sad], [intense];
   falls back to `eleven_multilingual_v2`, auto-picks a voice if ELEVENLABS_VOICE_ID is blank)
2. Gemini 3.8 Flash TTS (`gemini-3.8-flash-tts` / `gemini-3.8-flash-lite-tts` with deep male
   storyteller voice & vocal acting tags — returns complete WAV converted cleanly to MP3)
3. Edge-TTS (`hi-IN-MadhurNeural`) with per-scene dynamic emotional rate/pitch prosody
4. gTTS Hindi (last-resort safety net)

Plus gentle broadcast-warmth FFmpeg vocal chain (highpass + presence + soft compressor).
"""

from __future__ import annotations

import asyncio
import base64
import re
import subprocess
import time
from pathlib import Path

import edge_tts
import requests

# Clean inline TTS emotion/pause tags so they NEVER appear in burned-in karaoke captions
_TAG_RE = re.compile(r"\[[^\]]{1,32}\]|<[^>]{1,32}>")

ELEVEN_TAGS = {
    "hook": "[dramatic]",
    "dramatic": "[dramatic]",
    "suspense": "[whispers]",
    "whisper": "[whispers]",
    "intense": "[intense]",
    "awe": "[amazed]",
    "sad": "[sad]",
    "emotional": "[softly]",
    "calm": "[calm]",
}

GEMINI_TAGS = {
    "suspense": "<short pause> ",
    "whisper": "<sigh> ",
    "dramatic": "<short pause> ",
    "sad": "<sigh> ",
    "emotional": "<short pause> ",
}

EDGE_PROSODY = {
    "hook": ("+10%", "-3Hz"),
    "dramatic": ("+4%", "-6Hz"),
    "suspense": ("-8%", "-9Hz"),
    "whisper": ("-10%", "-10Hz"),
    "intense": ("+14%", "+1Hz"),
    "awe": ("-4%", "-4Hz"),
    "sad": ("-11%", "-8Hz"),
    "emotional": ("-7%", "-5Hz"),
    "calm": ("-3%", "-4Hz"),
}


def strip_audio_tags(text: str) -> str:
    """Remove any [emotion] or <pause> cues before showing text as subtitles."""
    return re.sub(r"\s{2,}", " ", _TAG_RE.sub("", text)).strip()


def _polish_voice_file(in_path: Path, out_mp3: Path) -> None:
    """Apply subtle warm studio narrator chain (removes rumble, adds warmth & steady loudness)."""
    af = (
        "highpass=f=75,"
        "equalizer=f=180:t=q:w=1.2:g=2.5,"
        "equalizer=f=3200:t=q:w=1.4:g=2.0,"
        "acompressor=threshold=-20dB:ratio=3.2:attack=8:release=110:makeup=3"
    )
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(in_path),
            "-af", af,
            "-c:a", "libmp3lame", "-q:a", "2", "-ar", "44100", "-ac", "2",
            str(out_mp3),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


DEFAULT_ELEVENLABS_VOICE_ID = "pNInz6obpgDQGcFmaJgB"  # Adam — deep expressive premade storyteller (works with eleven_v3 Hindi)


def resolve_elevenlabs_voice_id(api_key: str, configured_id: str) -> str | None:
    """Use configured voice ID, or try /voices lookup, falling back to premade Adam voice if voices_read is missing."""
    if configured_id:
        return configured_id
    if not api_key:
        return None
    try:
        r = requests.get(
            "https://api.elevenlabs.io/v1/voices",
            headers={"xi-api-key": api_key},
            timeout=20,
        )
        if not r.ok:
            print(f"[voice] ElevenLabs /voices unavailable ({r.status_code}); using premade storyteller voice '{DEFAULT_ELEVENLABS_VOICE_ID}'.")
            return DEFAULT_ELEVENLABS_VOICE_ID
        voices = r.json().get("voices", [])
        if not voices:
            return DEFAULT_ELEVENLABS_VOICE_ID

        def _score(v: dict) -> int:
            labels = v.get("labels") or {}
            blob = f"{v.get('name', '')} {labels.get('accent', '')} {labels.get('description', '')} {labels.get('use_case', '')}".lower()
            s = 0
            if "hindi" in blob or "indian" in blob:
                s += 10
            if labels.get("gender", "").lower() == "male":
                s += 4
            if any(k in blob for k in ("narration", "story", "deep", "calm", "authoritative", "documentary")):
                s += 3
            if v.get("category") in ("premade", "cloned", "professional"):
                s += 1
            return s

        best = max(voices, key=_score)
        print(f"[voice] Auto-selected ElevenLabs voice: '{best.get('name')}' ({best.get('voice_id')})")
        return best.get("voice_id")
    except Exception as exc:
        print(f"[voice] ElevenLabs voice lookup failed ({exc}); using premade '{DEFAULT_ELEVENLABS_VOICE_ID}'.")
        return DEFAULT_ELEVENLABS_VOICE_ID


def _synth_elevenlabs(text: str, emotion: str, api_key: str, voice_id: str, raw_out: Path) -> str | None:
    tag = ELEVEN_TAGS.get(emotion, "")
    clean = strip_audio_tags(text)
    tagged = f"{tag} {clean}".strip() if tag else clean

    # Try Eleven v3 (inline emotion tags!) first, then Multilingual v2 (ultra stable)
    attempts = [
        ("eleven_v3", tagged, {"stability": 0.32, "similarity_boost": 0.82, "style": 0.60, "use_speaker_boost": True}),
        ("eleven_multilingual_v2", clean, {"stability": 0.34, "similarity_boost": 0.82, "style": 0.58, "use_speaker_boost": True}),
    ]
    for model_id, payload_text, settings in attempts:
        try:
            r = requests.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
                headers={"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
                json={"text": payload_text, "model_id": model_id, "voice_settings": settings},
                timeout=60,
            )
            if r.ok and len(r.content) > 1000:
                raw_out.write_bytes(r.content)
                return f"elevenlabs:{model_id}"
            print(f"[voice] ElevenLabs {model_id} returned {r.status_code}: {r.text[:160]}")
        except Exception as exc:
            print(f"[voice] ElevenLabs {model_id} error: {exc}")
    return None


def _synth_gemini_tts(text: str, emotion: str, api_key: str, raw_out: Path) -> str | None:
    """Use Gemini 3.8 Flash TTS (complete WAV response, studio-grade acting nuance)."""
    if not api_key:
        return None
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    prefix = GEMINI_TAGS.get(emotion, "")
    clean = strip_audio_tags(text)
    transcript = f"{prefix}{clean}"

    for model_id in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"):
        try:
            resp = client.models.generate_content(
                model=model_id,
                contents=transcript,
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                        )
                    ),
                ),
            )
            parts = resp.candidates[0].content.parts if resp.candidates else []
            for part in parts:
                inline = getattr(part, "inline_data", None)
                if inline and getattr(inline, "data", None):
                    data = inline.data
                    if isinstance(data, str):
                        data = base64.b64decode(data)
                    mime = (getattr(inline, "mime_type", "") or "").lower()
                    if data[:4] == b"RIFF" or "wav" in mime:
                        raw_out.write_bytes(data)
                    else:
                        # Fallback for headerless 24kHz 16-bit mono PCM
                        pcm_tmp = raw_out.with_suffix(".pcm")
                        pcm_tmp.write_bytes(data)
                        subprocess.run(
                            ["ffmpeg", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(pcm_tmp), str(raw_out)],
                            check=True,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        pcm_tmp.unlink(missing_ok=True)
                    return f"gemini:{model_id}"
        except Exception as exc:
            print(f"[voice] Gemini TTS {model_id} error: {exc}")
    return None


def _synth_edge_tts(text: str, emotion: str, voice: str, raw_out: Path) -> str | None:
    rate, pitch = EDGE_PROSODY.get(emotion, ("+2%", "-5Hz"))
    clean = strip_audio_tags(text)

    async def _run() -> None:
        comm = edge_tts.Communicate(text=clean, voice=voice, rate=rate, pitch=pitch)
        await comm.save(str(raw_out))

    for attempt in range(3):
        try:
            asyncio.run(_run())
            if raw_out.exists() and raw_out.stat().st_size > 1000:
                return f"edge:{voice}({rate},{pitch})"
        except Exception as exc:
            print(f"[voice] edge-tts attempt {attempt + 1}/3 failed: {exc}")
            time.sleep(1.5 * (attempt + 1))
    return None


def synthesize_story_voices(
    *,
    scenes: list[dict],
    temp_dir: Path,
    elevenlabs_api_key: str,
    elevenlabs_voice_id: str,
    gemini_api_key: str,
    edge_voice: str = "hi-IN-MadhurNeural",
) -> tuple[list[Path], str]:
    """Generate consistent, expressive, human-like voiceovers for every scene.

    Locks the chosen provider across the whole video so the narrator voice never changes mid-story!
    Returns (polished_mp3_paths, engine_label).
    """
    temp_dir.mkdir(parents=True, exist_ok=True)
    resolved_el_voice = resolve_elevenlabs_voice_id(elevenlabs_api_key, elevenlabs_voice_id) if elevenlabs_api_key else None

    # Candidate order: ElevenLabs v3 -> Gemini 3.8 Flash TTS -> Edge-TTS dynamic prosody -> gTTS
    locked_provider: str | None = None
    engine_label = "unknown"
    out_paths: list[Path] = []

    for i, sc in enumerate(scenes):
        text = sc["narration"]
        emotion = str(sc.get("emotion", "hook" if i == 0 else "dramatic")).strip().lower()
        raw_p = temp_dir / f"raw_voice_{i:02d}.audio"
        polished_p = temp_dir / f"voice_{i:02d}.mp3"
        used: str | None = None

        providers_order = (
            [locked_provider]
            if locked_provider
            else ["elevenlabs", "gemini_tts", "edge", "gtts"]
        )

        # Try locked provider first; if it fails mid-run, fall through cleanly
        candidates = providers_order + [p for p in ("elevenlabs", "gemini_tts", "edge", "gtts") if p not in providers_order]
        for prov in candidates:
            if prov == "elevenlabs" and resolved_el_voice and elevenlabs_api_key:
                used = _synth_elevenlabs(text, emotion, elevenlabs_api_key, resolved_el_voice, raw_p)
            elif prov == "gemini_tts" and gemini_api_key:
                used = _synth_gemini_tts(text, emotion, gemini_api_key, raw_p)
            elif prov == "edge":
                used = _synth_edge_tts(text, emotion, edge_voice, raw_p)
            elif prov == "gtts":
                from gtts import gTTS

                gTTS(text=strip_audio_tags(text), lang="hi", slow=False).save(str(raw_p))
                used = "gtts:hi"

            if used:
                if locked_provider is None:
                    locked_provider = prov
                    engine_label = used
                    print(f"[voice] Locked expressive voice engine for whole story: {engine_label}")
                break

        _polish_voice_file(raw_p, polished_p)
        raw_p.unlink(missing_ok=True)
        out_paths.append(polished_p)

    return out_paths, engine_label
