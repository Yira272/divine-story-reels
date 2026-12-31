"""Generate word-by-word karaoke highlight ASS subtitles with Devanagari shaping."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.vfx_engine import THEMES


def _format_ass_time(seconds: float) -> str:
    total_cs = max(0, int(round(seconds * 100)))
    h, rem = divmod(total_cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean(text: str) -> str:
    return text.replace("\n", " ").replace("{", "").replace("}", "").strip()


def _chunk_words(text: str, words_per_chunk: int = 4) -> list[list[str]]:
    words = [w for w in text.split() if w.strip()]
    return [words[i : i + words_per_chunk] for i in range(0, len(words), words_per_chunk)]


def build_ass_subtitles(
    *,
    scene_audios: list[Any],
    out_path: Path,
    font_name: str,
    title: str,
    category: str = "cosmic",
    width: int = 1080,
    height: int = 1920,
) -> Path:
    """Create a viral word-by-word karaoke .ass file for Hindi Reels via libass."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    theme = THEMES.get(category, THEMES["cosmic"])
    badge = theme.badge_label

    header = f"""[Script Info]
Title: {title}
ScriptType: v4.00+
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709
PlayResX: {width}
PlayResY: {height}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: ReelMain,{font_name},76,&H00FFFFFF,{theme.karaoke_bgr},&H00080614,&H99000000,-1,0,0,0,100,100,0,0,1,7,4,2,72,72,390,1
Style: ReelHook,{font_name},52,&H00FFFFFF,{theme.karaoke_bgr},&H00120822,&HBB000000,-1,0,0,0,100,100,0,0,1,5,3,8,66,66,185,1
Style: ReelBadge,{font_name},34,{theme.badge_bgr},&H00FFFFFF,&H000A0618,&HCC000000,-1,0,0,0,100,100,4,0,3,10,0,8,60,60,115,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header.rstrip()]

    # Category pill badge visible subtly across the whole reel
    total_dur = sum(a.duration for a in scene_audios)
    lines.append(
        f"Dialogue: 2,0:00:00.00,{_format_ass_time(total_dur)},ReelBadge,,0,0,0,,{{\\fad(250,400)}}✦ {badge} ✦"
    )

    # Opening hook title card (first 4 seconds)
    safe_title = _clean(title)
    lines.append(
        f"Dialogue: 1,0:00:00.00,{_format_ass_time(min(4.0, total_dur))},ReelHook,,0,0,0,,{{\\fad(220,480)\\fscx105\\fscy105\\t(0,220,\\fscx100\\fscy100)}}{safe_title}"
    )

    cursor = 0.0
    for sa in scene_audios:
        chunks = _chunk_words(sa.text, words_per_chunk=4)
        if not chunks:
            cursor += sa.duration
            continue
        all_words = [w for ch in chunks for w in ch]
        weights = [max(2, len(w)) for w in all_words]
        total_w = sum(weights)

        w_idx_global = 0
        for ch in chunks:
            for local_i in range(len(ch)):
                w_start = cursor + sa.duration * (sum(weights[:w_idx_global]) / total_w)
                w_end = (
                    cursor + sa.duration
                    if w_idx_global == len(all_words) - 1
                    else cursor + sa.duration * (sum(weights[: w_idx_global + 1]) / total_w)
                )
                # Build phrase line with active word highlighted golden yellow & popped larger
                rendered_parts = []
                for j, raw_w in enumerate(ch):
                    cw = _clean(raw_w)
                    if j == local_i:
                        rendered_parts.append(
                            f"{{\\c{theme.karaoke_bgr}\\fscx115\\fscy115\\t(0,110,\\fscx106\\fscy106)}}{cw}{{\\rReelMain}}"
                        )
                    else:
                        rendered_parts.append(cw)
                text_line = " ".join(rendered_parts)
                lines.append(
                    f"Dialogue: 0,{_format_ass_time(w_start)},{_format_ass_time(w_end)},ReelMain,,0,0,0,,{text_line}"
                )
                w_idx_global += 1
        cursor += sa.duration

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path
