"""Render a character-locked custom Reel from custom_reel/manifest.json using repo VFX/audio/subtitle engines."""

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
    SceneAudio,
    _mix_scene_audio,
    get_duration,
    save_story_memory,
    save_used_topic,
)
from src.audio_designer import generate_story_soundtrack
from src.subtitles import build_ass_subtitles
from src.vfx_engine import render_animated_scene_clip
from src.voice_engine import synthesize_story_voices


def main() -> None:
    manifest_path = Path(os.environ.get("MANIFEST_PATH", "custom_reel/manifest.json"))
    dry_run = os.environ.get("DRY_RUN", "false").strip().lower() in {"1", "true", "yes"}
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    scenes = data["scenes"]
    category = data.get("category", "gods")
    mood = data.get("sound_mood", "epic_war")
    temp_dir = Path("temp_custom")
    temp_dir.mkdir(parents=True, exist_ok=True)

    # Prefer native Indian Hindi Edge-TTS (hi-IN-MadhurNeural) with dynamic emotion + studio EQ
    voice_paths, engine = synthesize_story_voices(
        scenes=scenes,
        temp_dir=temp_dir,
        elevenlabs_api_key="",
        elevenlabs_voice_id="",
        gemini_api_key="",
        edge_voice=os.environ.get("EDGE_TTS_VOICE", "hi-IN-MadhurNeural"),
    )
    print(f"[custom] voice_engine={engine}")

    raw_audios: list[SceneAudio] = []
    mixed_audio_paths: list[Path] = []
    for i, (sc, vp) in enumerate(zip(scenes, voice_paths)):
        dur = get_duration(vp) + 0.35
        mp = temp_dir / f"audio_{i:02d}.mp3"
        _mix_scene_audio(vp, mp, dur, i, mood)
        raw_audios.append(
            SceneAudio(
                index=i,
                audio_path=mp,
                duration=dur,
                text=sc["narration"],
                caption_text=sc.get("caption_hinglish", sc["narration"]),
                key_label=sc.get("key_label", ""),
            )
        )
        mixed_audio_paths.append(mp)

    total_dur = sum(a.duration for a in raw_audios)
    clip_paths: list[Path] = []
    scene_starts: list[float] = []
    cursor = 0.0
    for i, (sc, sa) in enumerate(zip(scenes, raw_audios)):
        cp = temp_dir / f"clip_{i:02d}.mp4"
        print(f"[custom] Rendering scene {i + 1}/{len(scenes)} ({sc['style']}, {sa.duration:.1f}s)...")
        render_animated_scene_clip(
            image_path=Path(sc["image"]),
            is_procedural=False,
            category=category if sc["style"] == "divine_radiance" else "cosmic",
            motion=sc.get("motion", "zoom_in"),
            duration=sa.duration,
            start_offset=cursor,
            total_duration=total_dur,
            out_clip=cp,
            animation_style=sc.get("style", "divine_radiance"),
            width=VIDEO_WIDTH,
            height=VIDEO_HEIGHT,
            fps=VIDEO_FPS,
            seed=503 + i * 61,
        )
        clip_paths.append(cp)
        scene_starts.append(cursor)
        cursor += sa.duration

    v_list = temp_dir / "video_list.txt"
    v_list.write_text("\n".join(f"file '{p.resolve()}'" for p in clip_paths) + "\n", encoding="utf-8")
    merged_video = temp_dir / "merged_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(v_list), "-c", "copy", str(merged_video)], check=True)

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
        seed=int(data.get("audio_seed", 2027)),
    )

    filter_complex = (
        "[0:v]ass=captions.ass[vout];"
        "[2:a]volume=0.34,apad[bgm];"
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
