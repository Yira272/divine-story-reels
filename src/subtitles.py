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


# Reference-matched metallic gold (#E5C158 in ASS BGR) & crisp yellow (#FFD633)
REF_GOLD_BGR = "&H0033D6FF&"
PLAQUE_GOLD_BGR = "&H0058C1E5&"
PLAQUE_BG_BGR = "&H45240E2D&"


def _style_hook_title(title: str) -> str:
    """Color leading key words golden-yellow and trailing words crisp white (matches reference banner)."""
    words = [w for w in _clean(title).split() if w]
    if not words:
        return ""
    if len(words) == 1:
        return f"{{\\c{REF_GOLD_BGR}}}{words[0].upper()}"
    split_at = max(1, len(words) - 1) if len(words) <= 3 else max(2, len(words) // 2 + 1)
    gold_part = " ".join(words[:split_at]).upper()
    white_part = " ".join(words[split_at:]).upper()
    return f"{{\\c{REF_GOLD_BGR}}}{gold_part} {{\\c&H00FFFFFF&}}{white_part}"


def _build_notched_plaque_draw(w: int, h: int, notch: int = 12) -> str:
    """ASS vector path for dark-plum gold-bordered rectangular plaque with inward-notched corners."""
    return (
        f"m {notch} 0 l {w - notch} 0 l {w - notch} {notch} l {w} {notch} "
        f"l {w} {h - notch} l {w - notch} {h - notch} l {w - notch} {h} "
        f"l {notch} {h} l {notch} {h - notch} l 0 {h - notch} "
        f"l 0 {notch} l {notch} {notch}"
    )


def build_ass_subtitles(
    *,
    scene_audios: list[Any],
    out_path: Path,
    font_name: str,
    title: str,
    category: str = "cosmic",
    badge_override: str = "",
    width: int = 1080,
    height: int = 1920,
) -> Path:
    """Create viral Hinglish/Hindi .ass subtitles + gold-bordered Devanagari keyword plaques."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    theme = THEMES.get(category, THEMES["cosmic"])
    badge = _clean(badge_override).upper() if badge_override and _clean(badge_override) else theme.badge_label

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
Style: ReelMain,{font_name},62,&H00FFFFFF,{REF_GOLD_BGR},&H00080512,&HAA000000,-1,0,0,0,100,100,0,0,1,7,3,2,72,140,420,1
Style: ReelHook,{font_name},52,&H00FFFFFF,{REF_GOLD_BGR},&H000B0618,&HBB000000,-1,0,0,0,100,100,1,0,1,7,4,8,72,120,142,1
Style: ReelBadge,{font_name},28,{PLAQUE_GOLD_BGR},&H00FFFFFF,&H00120926,&HD0000000,-1,0,0,0,100,100,3,0,3,9,0,8,60,60,92,1
Style: ReelPlaqueBg,Noto Sans,1,{PLAQUE_BG_BGR},&H00FFFFFF,{PLAQUE_GOLD_BGR},&H00000000,0,0,0,0,100,100,0,0,1,3,2,5,0,0,0,1
Style: ReelPlaqueText,Noto Sans Devanagari,56,{PLAQUE_GOLD_BGR},&H00FFFFFF,&H0014081E,&H99000000,-1,0,0,0,100,100,0,0,1,3,2,5,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header.rstrip()]

    total_dur = sum(a.duration for a in scene_audios)
    # Compact location/category pill near top bar
    lines.append(
        f"Dialogue: 2,0:00:00.00,{_format_ass_time(total_dur)},ReelBadge,,0,0,0,,{{\\fad(250,400)}}{badge}"
    )

    # Opening hook title (first 4.0s, clean stroke with zero harsh background rectangle)
    styled_title = _style_hook_title(title)
    if styled_title:
        lines.append(
            f"Dialogue: 1,0:00:00.00,{_format_ass_time(min(4.0, total_dur))},ReelHook,,0,0,0,,{{\\fad(260,520)\\fscx104\\fscy104\\t(0,260,\\fscx100\\fscy100)}}{styled_title}"
        )

    cursor = 0.0
    plaque_cx = width // 2
    plaque_cy = 300
    for idx_s, sa in enumerate(scene_audios):
        # Optional @anuragsir__ signature metallic-gold notched keyword plaque (skip scene 0 so hook title breathes)
        key_label = _clean(getattr(sa, "key_label", "") or "")
        if key_label and idx_s >= 1:
            p_start = cursor + 0.25
            p_end = min(cursor + sa.duration - 0.30, p_start + 3.2)
            if p_end > p_start + 0.6:
                pw = max(210, min(680, len(key_label) * 38 + 92))
                ph = 94
                draw_path = _build_notched_plaque_draw(pw, ph, notch=11)
                lines.append(
                    f"Dialogue: 3,{_format_ass_time(p_start)},{_format_ass_time(p_end)},ReelPlaqueBg,,0,0,0,,"
                    f"{{\\an5\\pos({plaque_cx},{plaque_cy})\\fad(320,420)\\p1}}{draw_path}{{\\p0}}"
                )
                lines.append(
                    f"Dialogue: 4,{_format_ass_time(p_start)},{_format_ass_time(p_end)},ReelPlaqueText,,0,0,0,,"
                    f"{{\\an5\\pos({plaque_cx},{plaque_cy})\\fad(320,420)\\fscx92\\fscy92\\t(0,240,\\fscx100\\fscy100)}}{key_label}"
                )

        # Prefer exact Whisper word-level timestamps when attached to SceneAudio!
        whisper_timings = getattr(sa, "word_timings", None)
        if whisper_timings:
            timed_words = [(float(s), float(e), str(w)) for s, e, w in whisper_timings if str(w).strip()]
        else:
            display_text = (getattr(sa, "caption_text", "") or sa.text).strip()
            raw_words = [w for w in display_text.split() if w.strip()]
            if not raw_words:
                cursor += sa.duration
                continue
            weights = [max(2, len(w)) for w in raw_words]
            total_w = sum(weights)
            timed_words = []
            for wi, w in enumerate(raw_words):
                s = sa.duration * (sum(weights[:wi]) / total_w)
                e = sa.duration if wi == len(raw_words) - 1 else sa.duration * (sum(weights[: wi + 1]) / total_w)
                timed_words.append((s, e, w))

        if not timed_words:
            cursor += sa.duration
            continue

        # Group into crisp 4-word mobile-readable chunks using exact per-word timings
        chunks = [timed_words[i : i + 4] for i in range(0, len(timed_words), 4)]
        for ch in chunks:
            for local_i, (s_rel, e_rel, _) in enumerate(ch):
                w_start = cursor + max(0.0, s_rel)
                if local_i < len(ch) - 1:
                    next_s = cursor + max(0.0, ch[local_i + 1][0])
                    w_end = next_s if (next_s - (cursor + e_rel)) <= 0.35 else cursor + e_rel
                else:
                    w_end = cursor + e_rel
                if w_end <= w_start + 0.04:
                    w_end = w_start + 0.08
                rendered_parts = []
                for j, (_, _, raw_w) in enumerate(ch):
                    cw = _clean(raw_w)
                    if j == local_i:
                        rendered_parts.append(
                            f"{{\\c{REF_GOLD_BGR}\\fscx108\\fscy108\\t(0,110,\\fscx102\\fscy102)}}{cw}{{\\rReelMain}}"
                        )
                    else:
                        rendered_parts.append(cw)
                text_line = " ".join(rendered_parts)
                lines.append(
                    f"Dialogue: 0,{_format_ass_time(w_start)},{_format_ass_time(w_end)},ReelMain,,0,0,0,,{text_line}"
                )
        cursor += sa.duration

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path
