"""Render a character-locked custom Reel from custom_reel/manifest.json with ALL v3 upgrades:
- FREE multi-voice character dialogues (Edge-TTS male/female/divine-echo/booming-villain)
- Whisper (faster-whisper) word-level Hindi -> Hinglish caption alignment
- Smooth 0.42s FFmpeg xfade slide/dissolve editing (zero voice overlap, zero drift)
- Trendy randomized Indian raga BGM + rhythmic pulse + climax riser + synced SFX
- Metallic-gold Devanagari keyword plaques
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from main import (
    OUT_CAPTION,
    OUT_VIDEO,
    SUBTITLE_FONT,
    VIDEO_FPS,
    VIDEO_HEIGHT,
    VIDEO_WIDTH,
    XFADE_DUR,
    SceneAudio,
    _merge_clips_with_smooth_xfade,
    _mix_scene_audio,
    get_duration,
    save_story_memory,
    save_used_topic,
)
from src.audio_designer import generate_story_soundtrack
from src.subtitles import build_ass_subtitles
from src.vfx_engine import render_animated_scene_clip
from src.voice_engine import strip_audio_tags, synthesize_story_voices
from src.whisper_align import align_scene_captions_whisper


def main() -> None:
    manifest_path = Path(os.environ.get("MANIFEST_PATH", "custom_reel/manifest.json"))
    dry_run = os.environ.get("DRY_RUN", "false").strip().lower() in {"1", "true", "yes"}
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    scenes = data["scenes"]
    category = data.get("category", "gods")
    mood = data.get("sound_mood", "divine_devotional")
    anim_style = data.get("animation_style", "divine_radiance")
    temp_dir = Path("temp_custom")
    temp_dir.mkdir(parents=True, exist_ok=True)

    # 1. FREE multi-voice Hindi neural voices (narrator + distinct character voices!)
    voice_paths, engine = synthesize_story_voices(
        scenes=scenes,
        temp_dir=temp_dir,
        elevenlabs_api_key="",
        elevenlabs_voice_id="",
        gemini_api_key="",
        edge_voice=os.environ.get("EDGE_TTS_VOICE", "hi-IN-MadhurNeural"),
    )
    print(f"[custom] voice_engine={engine}")

    # 2. Mix voices + run Whisper word-level caption timing alignment per scene
    raw_audios: list[SceneAudio] = []
    mixed_audio_paths: list[Path] = []
    for i, (sc, vp) in enumerate(zip(scenes, voice_paths)):
        dur = get_duration(vp) + 0.46
        mp = temp_dir / f"audio_{i:02d}.mp3"
        _mix_scene_audio(vp, mp, dur, i, mood)

        clean_text = strip_audio_tags(sc["narration"])
        caption_hinglish = strip_audio_tags(sc.get("caption_hinglish", sc["narration"]))
        segs = sc.get("dialogue_segments")
        if isinstance(segs, list) and any(str(s.get("voice_role", "narrator")).lower() != "narrator" for s in segs):
            j_hi = " ".join(strip_audio_tags(str(s.get("text", ""))) for s in segs if str(s.get("text", "")).strip())
            j_hg = " ".join(strip_audio_tags(str(s.get("text_hinglish") or s.get("text") or "")) for s in segs if str(s.get("text_hinglish") or s.get("text") or "").strip())
            if j_hi:
                clean_text = j_hi
            if j_hg:
                caption_hinglish = j_hg

        word_timings = align_scene_captions_whisper(vp, caption_hinglish, dur)
        raw_audios.append(
            SceneAudio(
                index=i,
                audio_path=mp,
                duration=dur,
                text=clean_text,
                caption_text=caption_hinglish,
                key_label=sc.get("key_label", ""),
                word_timings=word_timings,
            )
        )
        mixed_audio_paths.append(mp)

    # 3. Render clips with +XFADE_DUR tail pad so smooth xfade transitions have zero voice overlap
    total_dur = sum(a.duration for a in raw_audios)
    clip_paths: list[Path] = []
    scene_starts: list[float] = []
    cursor = 0.0
    for i, (sc, sa) in enumerate(zip(scenes, raw_audios)):
        cp = temp_dir / f"clip_{i:02d}.mp4"
        clip_dur = sa.duration + (XFADE_DUR if i < len(scenes) - 1 else 0.0)
        print(f"[custom] Rendering scene {i + 1}/{len(scenes)} ({sc['style']}, {sa.duration:.1f}s + pad)...")
        render_animated_scene_clip(
            image_path=Path(sc["image"]),
            is_procedural=False,
            category=category if sc["style"] == "divine_radiance" else "cosmic",
            motion=sc.get("motion", "zoom_in"),
            duration=clip_dur,
            start_offset=cursor,
            total_duration=total_dur,
            out_clip=cp,
            animation_style=sc.get("style", anim_style),
            width=VIDEO_WIDTH,
            height=VIDEO_HEIGHT,
            fps=VIDEO_FPS,
            seed=709 + i * 67,
        )
        clip_paths.append(cp)
        scene_starts.append(cursor)
        cursor += sa.duration

    merged_video = temp_dir / "merged_video.mp4"
    _merge_clips_with_smooth_xfade(
        clip_paths=clip_paths,
        audio_durations=[sa.duration for sa in raw_audios],
        out_video=merged_video,
        animation_style=anim_style,
        xfade_dur=XFADE_DUR,
    )

    a_list = temp_dir / "audio_list.txt"
    a_list.write_text("\n".join(f"file '{p.resolve()}'" for p in mixed_audio_paths) + "\n", encoding="utf-8")
    merged_audio = temp_dir / "merged_audio.mp3"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(a_list), "-c:a", "libmp3lame", "-q:a", "2", str(merged_audio)], check=True)

    build_ass_subtitles(
        scene_audios=raw_audios,
        out_path=temp_dir / "captions.ass",
        font_name=SUBTITLE_FONT,
        title=data.get("title_hinglish", data.get("title", "")),
        category=category,
        badge_override=data.get("location_badge", ""),
        width=VIDEO_WIDTH,
        height=VIDEO_HEIGHT,
    )

    bgm_p = generate_story_soundtrack(
        mood=mood,
        total_duration=total_dur,
        scene_starts=scene_starts,
        scene_sfx=[str(sc.get("sfx_cue", "")) for sc in scenes],
        out_mp3=temp_dir / "story_soundtrack.mp3",
        seed=int(data.get("audio_seed", 3089)),
    )

    filter_complex = (
        "[0:v]ass=captions.ass[vout];"
        "[2:a]volume=0.33,apad[bgm];"
        "[1:a]volume=1.0[vo];"
        "[vo][bgm]amix=inputs=2:duration=first:normalize=0[aout]"
    )
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(merged_video.resolve()),
            "-i", str(merged_audio.resolve()),
            "-i", str(bgm_p.resolve()),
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
    OUT_CAPTION.write_text(data["caption"].strip() + "\n", encoding="utf-8")
    if not dry_run:
        save_used_topic(data["topic"], category)
        save_story_memory(data, category)
    print(f"[custom] DONE: {OUT_VIDEO} ({total_dur:.1f}s)")


if __name__ == "__main__":
    main()
