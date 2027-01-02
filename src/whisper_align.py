"""Whisper (faster-whisper) word-level timestamp alignment for Hindi VO -> Hinglish captions.

Uses the lightweight CPU int8 'base' model (cached automatically) to extract exact
spoken word & pause timestamps from each scene's audio, then aligns the exact Hinglish
caption words onto the real spoken timeline so captions never drift into silences.
"""

from __future__ import annotations

import os
from pathlib import Path

_WHISPER_MODEL = None
_WHISPER_FAILED = False


def _load_whisper_model():
    global _WHISPER_MODEL, _WHISPER_FAILED
    if _WHISPER_FAILED:
        return None
    if _WHISPER_MODEL is not None:
        return _WHISPER_MODEL
    try:
        from faster_whisper import WhisperModel

        model_name = os.environ.get("WHISPER_MODEL", "base").strip() or "base"
        print(f"[whisper] Loading faster-whisper '{model_name}' (CPU int8)...")
        _WHISPER_MODEL = WhisperModel(model_name, device="cpu", compute_type="int8")
        return _WHISPER_MODEL
    except Exception as exc:
        _WHISPER_FAILED = True
        print(f"[whisper] Unavailable ({exc}) — falling back to syllable-weighted timing.")
        return None


def _word_weight(word: str) -> float:
    cleaned = "".join(ch for ch in word if ch.isalnum())
    base = max(2, len(cleaned))
    # Subtle extra pause weight on punctuation
    if any(p in word for p in ("...", "—", "?", "!")):
        base += 1.6
    elif any(p in word for p in (",", ";", ":")):
        base += 0.8
    return float(base)


def _align_hinglish_to_whisper(
    hinglish_words: list[str],
    whisper_words: list[tuple[float, float, str]],
    duration: float,
) -> list[tuple[float, float, str]]:
    """Map exact Hinglish words onto Whisper's real spoken timestamps (preserving real pauses)."""
    n_h = len(hinglish_words)
    n_w = len(whisper_words)
    if n_h == 0:
        return []
    if n_w == 0:
        return []

    # Direct 1-to-1 exact alignment when Whisper word count matches Hinglish word count!
    if n_h == n_w:
        out: list[tuple[float, float, str]] = []
        for idx, (hw, (ws, we, _)) in enumerate(zip(hinglish_words, whisper_words)):
            s = max(0.0, min(duration, float(ws)))
            e = max(s + 0.06, min(duration, float(we)))
            # Hold cleanly up to next word start (clamped so long pauses stay visible cleanly)
            if idx < n_h - 1:
                nxt_s = max(e, min(duration, float(whisper_words[idx + 1][0])))
                if nxt_s - e <= 0.45:
                    e = nxt_s
            out.append((s, e, hw))
        return out

    # Proportional alignment mapped ONLY over Whisper's actual spoken segments (skips lead/tail silence & respects pauses!)
    seg_starts: list[float] = []
    seg_ends: list[float] = []
    seg_durs: list[float] = []
    for ws, we, _ in whisper_words:
        s = max(0.0, min(duration, float(ws)))
        e = max(s + 0.04, min(duration, float(we)))
        seg_starts.append(s)
        seg_ends.append(e)
        seg_durs.append(e - s)

    total_speech = sum(seg_durs)
    if total_speech <= 0.1:
        return []

    cum_speech: list[float] = [0.0]
    for d in seg_durs:
        cum_speech.append(cum_speech[-1] + d)

    def _speech_pos_to_time(pos: float) -> float:
        pos = max(0.0, min(total_speech, pos))
        for k in range(len(seg_durs)):
            if pos <= cum_speech[k + 1] or k == len(seg_durs) - 1:
                local = (pos - cum_speech[k]) / max(1e-6, seg_durs[k])
                return seg_starts[k] + local * seg_durs[k]
        return seg_ends[-1]

    weights = [_word_weight(w) for w in hinglish_words]
    total_wt = sum(weights) or 1.0
    out = []
    acc = 0.0
    for idx, (hw, wt) in enumerate(zip(hinglish_words, weights)):
        p0 = total_speech * (acc / total_wt)
        acc += wt
        p1 = total_speech * (acc / total_wt)
        s = _speech_pos_to_time(p0)
        e = max(s + 0.06, _speech_pos_to_time(p1))
        if idx > 0 and s < out[-1][1]:
            s = out[-1][1]
            e = max(s + 0.06, e)
        out.append((min(duration, s), min(duration, e), hw))
    return out


def _decode_audio_16k_mono(audio_path: Path):
    """Decode any MP3/WAV to a 16kHz mono float32 numpy array via FFmpeg (bypasses PyAV bugs)."""
    import subprocess
    import numpy as np

    cmd = [
        "ffmpeg", "-v", "error", "-nostdin",
        "-i", str(audio_path),
        "-f", "s16le", "-ac", "1", "-ar", "16000",
        "-",
    ]
    pcm = subprocess.check_output(cmd)
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


def align_scene_captions_whisper(
    audio_path: Path,
    hinglish_text: str,
    duration: float,
) -> list[tuple[float, float, str]] | None:
    """Return exact [(start_s, end_s, word), ...] inside [0, duration], or None on fallback."""
    words = [w for w in (hinglish_text or "").split() if w.strip()]
    if not words:
        return None
    model = _load_whisper_model()
    if model is None:
        return None

    try:
        audio_np = _decode_audio_16k_mono(audio_path)
        segments, _info = model.transcribe(
            audio_np,
            language="hi",
            word_timestamps=True,
            vad_filter=False,
            beam_size=1,
            condition_on_previous_text=False,
        )
        whisper_words: list[tuple[float, float, str]] = []
        for seg in segments:
            for w in getattr(seg, "words", None) or []:
                txt = str(getattr(w, "word", "")).strip()
                if txt:
                    whisper_words.append((float(w.start), float(w.end), txt))
        if not whisper_words:
            print(f"[whisper] No words detected in {audio_path.name}; falling back.")
            return None
        aligned = _align_hinglish_to_whisper(words, whisper_words, duration)
        if aligned:
            print(
                f"[whisper] {audio_path.name}: {len(whisper_words)} spoken words -> "
                f"aligned {len(aligned)} captions ({aligned[0][0]:.2f}s..{aligned[-1][1]:.2f}s)"
            )
            return aligned
    except Exception as exc:
        print(f"[whisper] Alignment failed on {audio_path.name}: {exc}")
    return None
