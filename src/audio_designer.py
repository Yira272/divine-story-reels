"""Procedural randomized story-matched background music & per-scene SFX engine (100% copyright-free).

Every reel gets a UNIQUE stereo musical score (randomized root key, tempo, scale, and instrument layers)
plus story-driven per-scene SFX cues:
- boom: Deep cinematic sub-bass impact drop
- whoosh: Fast stereo whip-pan swoosh
- bell: Resonant temple ghanti / singing-bowl chime
- thunder: Rolling low-frequency storm thunder crack
- shankh: Sacred resonant conch / heroic brass swell
- heartbeat: Tense suspense double-thump pulse
- riser: Ascending climax tension sweep
- sparkle: Magical ascending divine chime shimmer
- none: Emotional quiet space
"""

from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path

import numpy as np

MOOD_FOR_CATEGORY = {
    "cosmic": "cosmic_synth",
    "gods": "divine_devotional",
    "garud_puran": "dark_mystery",
    "ramayan": "epic_war",
    "mahabharat": "epic_war",
    "vikram_betal": "dark_mystery",
}

VALID_MOODS = ("cosmic_synth", "epic_war", "dark_mystery", "divine_devotional")
VALID_SFX_CUES = ("boom", "whoosh", "bell", "thunder", "shankh", "heartbeat", "riser", "sparkle", "none")

# Curated Indian/cinematic root frequencies (Hz) for rich non-repetitive scores
ROOT_KEYS = {
    "epic_war": [65.41, 73.42, 82.41, 87.31, 98.00],       # C2, D2, E2, F2, G2
    "dark_mystery": [55.00, 61.74, 49.00, 58.27, 65.41],   # A1, B1, G1, Bb1, C2
    "divine_devotional": [130.81, 146.83, 164.81, 174.61, 196.00],  # C3, D3, E3, F3, G3
    "cosmic_synth": [65.41, 73.42, 82.41, 92.50, 98.00],   # C2, D2, E2, F#2, G2
}

# Scale semitone ratios inspired by Indian ragas (Shivaranjani, Bhairav, Yaman, Darbari)
RAGA_SCALES = {
    "bhairav": [1.0, 1.059, 1.260, 1.335, 1.498, 1.587, 1.888, 2.0],
    "shivaranjani": [1.0, 1.122, 1.189, 1.498, 1.682, 2.0],
    "yaman": [1.0, 1.122, 1.260, 1.414, 1.498, 1.682, 1.888, 2.0],
    "darbari": [1.0, 1.122, 1.189, 1.335, 1.498, 1.587, 1.782, 2.0],
}


def pick_sound_mood(category: str, requested: str = "") -> str:
    if requested and requested.strip().lower() in VALID_MOODS:
        return requested.strip().lower()
    return MOOD_FOR_CATEGORY.get(category, "cosmic_synth")


def _write_wav_and_encode_mp3(left: np.ndarray, right: np.ndarray, sample_rate: int, out_mp3: Path) -> Path:
    stereo = np.nan_to_num(np.stack([left, right], axis=1), nan=0.0, posinf=0.0, neginf=0.0)
    peak = float(np.max(np.abs(stereo))) if stereo.size else 1.0
    if peak > 1e-4:
        stereo = (stereo / peak) * 0.88
    pcm16 = np.clip(stereo * 32767.0, -32768, 32767).astype(np.int16)

    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "s16le", "-ar", str(sample_rate), "-ac", "2", "-i", "-",
        "-c:a", "libmp3lame", "-q:a", "3",
        str(out_mp3),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    proc.stdin.write(pcm16.tobytes())
    proc.stdin.close()
    stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    if proc.wait() != 0:
        raise RuntimeError(f"Audio encode failed: {stderr[-800:]}")
    return out_mp3


def _add_boom(buf: np.ndarray, sr: int, start_s: float, dur_s: float = 0.9, freq0: float = 115.0, freq1: float = 34.0, amp: float = 0.55) -> None:
    i0 = int(start_s * sr)
    n = min(int(dur_s * sr), len(buf) - i0)
    if n <= 0 or i0 < 0:
        return
    t = np.arange(n, dtype=np.float32) / sr
    phase = 2.0 * math.pi * (freq1 * t + (freq0 - freq1) * (1.0 - np.exp(-t * 9.0)) / 9.0)
    env = np.exp(-t * 4.2) * np.minimum(1.0, t / 0.012)
    buf[i0 : i0 + n] += np.sin(phase) * env * amp


def _add_bell(buf_l: np.ndarray, buf_r: np.ndarray, sr: int, start_s: float, freq: float = 528.0, dur_s: float = 2.8, amp: float = 0.24) -> None:
    i0 = int(start_s * sr)
    n = min(int(dur_s * sr), len(buf_l) - i0)
    if n <= 0 or i0 < 0:
        return
    t = np.arange(n, dtype=np.float32) / sr
    env = np.exp(-t * 1.9) * np.minimum(1.0, t / 0.008)
    sig = (
        np.sin(2 * math.pi * freq * t)
        + 0.48 * np.sin(2 * math.pi * freq * 2.01 * t) * np.exp(-t * 1.4)
        + 0.22 * np.sin(2 * math.pi * freq * 2.76 * t) * np.exp(-t * 2.6)
    ) * env * amp
    buf_l[i0 : i0 + n] += sig * 0.92
    buf_r[i0 : i0 + n] += sig * 1.05


def _add_whoosh(buf_l: np.ndarray, buf_r: np.ndarray, sr: int, start_s: float, dur_s: float = 0.55, amp: float = 0.22, seed: int = 1) -> None:
    i0 = int(start_s * sr)
    n = min(int(dur_s * sr), len(buf_l) - i0)
    if n <= 0 or i0 < 0:
        return
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal(n).astype(np.float32)
    kernel = np.hanning(19).astype(np.float32)
    kernel /= kernel.sum()
    smooth = np.convolve(noise, kernel, mode="same")
    t = np.linspace(0.0, 1.0, n, dtype=np.float32)
    env = (np.clip(np.sin(t * math.pi), 0.0, 1.0) ** 1.6) * amp
    buf_l[i0 : i0 + n] += smooth * env * (1.0 - 0.55 * t)
    buf_r[i0 : i0 + n] += smooth * env * (0.45 + 0.55 * t)


def _add_thunder(buf_l: np.ndarray, buf_r: np.ndarray, sr: int, start_s: float, dur_s: float = 2.6, amp: float = 0.46, seed: int = 3) -> None:
    """Deep rolling storm thunder rumble + bright initial snap."""
    i0 = int(start_s * sr)
    n = min(int(dur_s * sr), len(buf_l) - i0)
    if n <= 0 or i0 < 0:
        return
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float32) / sr
    noise_l = rng.standard_normal(n).astype(np.float32)
    noise_r = rng.standard_normal(n).astype(np.float32)
    # Heavy low-pass rumble kernel
    k = np.hanning(85).astype(np.float32)
    k /= k.sum()
    rumble_l = np.convolve(noise_l, k, mode="same")
    rumble_r = np.convolve(noise_r, k, mode="same")
    mod = 0.65 + 0.35 * np.sin(2 * math.pi * 2.8 * t + 0.4) * np.cos(2 * math.pi * 1.1 * t)
    env = np.minimum(1.0, t / 0.06) * np.exp(-t * 1.15) * amp
    buf_l[i0 : i0 + n] += rumble_l * mod * env * 2.6
    buf_r[i0 : i0 + n] += rumble_r * mod * env * 2.6
    _add_boom(buf_l, sr, start_s, dur_s=0.65, freq0=95.0, freq1=28.0, amp=amp * 0.65)
    _add_boom(buf_r, sr, start_s, dur_s=0.65, freq0=92.0, freq1=28.0, amp=amp * 0.65)


def _add_shankh(buf_l: np.ndarray, buf_r: np.ndarray, sr: int, start_s: float, root: float = 196.0, dur_s: float = 3.1, amp: float = 0.28) -> None:
    """Sacred resonant conch / heroic horn swell."""
    i0 = int(start_s * sr)
    n = min(int(dur_s * sr), len(buf_l) - i0)
    if n <= 0 or i0 < 0:
        return
    t = np.arange(n, dtype=np.float32) / sr
    # Gentle pitch glide up into steady resonant note
    vib = 1.0 + 0.008 * np.sin(2 * math.pi * 5.2 * t)
    glide = 1.0 - 0.04 * np.exp(-t * 5.5)
    freq = root * vib * glide
    phase = 2.0 * math.pi * np.cumsum(freq) / sr
    sig = (np.sin(phase) + 0.42 * np.sin(2 * phase) + 0.20 * np.sin(3 * phase) + 0.09 * np.sin(4 * phase))
    env = np.minimum(1.0, t / 0.42) * np.exp(-np.maximum(0.0, t - dur_s * 0.55) * 2.2) * amp
    buf_l[i0 : i0 + n] += sig * env * 0.94
    buf_r[i0 : i0 + n] += sig * env * 1.04


def _add_bansuri_note(buf_l: np.ndarray, buf_r: np.ndarray, sr: int, start_s: float, freq: float, dur_s: float = 1.6, amp: float = 0.14, seed: int = 5) -> None:
    """Warm breathy flute-like melodic tone."""
    i0 = int(start_s * sr)
    n = min(int(dur_s * sr), len(buf_l) - i0)
    if n <= 0 or i0 < 0:
        return
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float32) / sr
    vib = 1.0 + 0.007 * np.sin(2 * math.pi * 4.8 * t)
    phase = 2.0 * math.pi * np.cumsum(freq * vib) / sr
    breath = np.convolve(rng.standard_normal(n).astype(np.float32), np.hanning(11) / 5.5, mode="same") * 0.06
    env = np.minimum(1.0, t / 0.18) * np.exp(-np.maximum(0.0, t - dur_s * 0.45) * 2.6) * amp
    sig = (np.sin(phase) + 0.18 * np.sin(2 * phase) + breath) * env
    buf_l[i0 : i0 + n] += sig * 1.05
    buf_r[i0 : i0 + n] += sig * 0.90


def _add_riser(buf_l: np.ndarray, buf_r: np.ndarray, sr: int, start_s: float, dur_s: float = 1.4, amp: float = 0.24, seed: int = 9) -> None:
    """Ascending cinematic tension sweep leading into a dramatic reveal."""
    i0 = int(start_s * sr)
    n = min(int(dur_s * sr), len(buf_l) - i0)
    if n <= 0 or i0 < 0:
        return
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float32) / sr
    p = t / max(0.05, dur_s)
    freq = 90.0 + (620.0 - 90.0) * (p**2.1)
    phase = 2.0 * math.pi * np.cumsum(freq) / sr
    noise = np.convolve(rng.standard_normal(n).astype(np.float32), np.hanning(15) / 7.5, mode="same") * 0.35
    env = (p**2.2) * np.exp(-np.maximum(0.0, p - 0.94) * 35.0) * amp
    sig = (0.65 * np.sin(phase) + noise) * env
    buf_l[i0 : i0 + n] += sig * (0.85 + 0.30 * p)
    buf_r[i0 : i0 + n] += sig * (1.15 - 0.30 * p)


def _add_sparkle(buf_l: np.ndarray, buf_r: np.ndarray, sr: int, start_s: float, scale_freqs: list[float], amp: float = 0.16) -> None:
    """Magical ascending chime shimmer for divine blessings/boons."""
    for k, f in enumerate(scale_freqs[:5]):
        _add_bell(buf_l, buf_r, sr, start_s + k * 0.09, freq=f * 2.0, dur_s=1.4, amp=amp * (0.85 ** k))


def _apply_scene_sfx(
    cue: str,
    left: np.ndarray,
    right: np.ndarray,
    sr: int,
    start_s: float,
    root: float,
    scale_freqs: list[float],
    seed: int,
    is_hook: bool = False,
) -> None:
    norm = (cue or "").strip().lower()
    if norm == "none" and not is_hook:
        return
    if is_hook and norm not in ("thunder", "shankh", "boom", "riser"):
        _add_boom(left, sr, start_s, dur_s=0.95, freq0=125.0, freq1=34.0, amp=0.52)
        _add_boom(right, sr, start_s, dur_s=0.95, freq0=122.0, freq1=33.0, amp=0.52)
    if norm == "thunder":
        _add_thunder(left, right, sr, start_s, dur_s=2.4, amp=0.45, seed=seed)
    elif norm == "shankh":
        _add_shankh(left, right, sr, start_s, root=max(165.0, root * 2.0), dur_s=3.0, amp=0.28)
    elif norm == "bell":
        _add_bell(left, right, sr, start_s, freq=scale_freqs[seed % len(scale_freqs)] * 2.0, dur_s=3.0, amp=0.26)
    elif norm == "heartbeat":
        for offset, amp in ((0.0, 0.36), (0.28, 0.25), (1.1, 0.30), (1.38, 0.22)):
            _add_boom(left, sr, start_s + offset, dur_s=0.30, freq0=78.0, freq1=34.0, amp=amp)
            _add_boom(right, sr, start_s + offset, dur_s=0.30, freq0=76.0, freq1=33.0, amp=amp)
    elif norm == "riser":
        _add_riser(left, right, sr, max(0.0, start_s - 0.5), dur_s=1.5, amp=0.25, seed=seed)
    elif norm == "sparkle":
        _add_sparkle(left, right, sr, start_s, scale_freqs, amp=0.17)
    elif norm == "boom":
        _add_boom(left, sr, start_s, dur_s=1.0, freq0=132.0, freq1=30.0, amp=0.58)
        _add_boom(right, sr, start_s, dur_s=1.0, freq0=128.0, freq1=30.0, amp=0.58)
        _add_whoosh(left, right, sr, max(0.0, start_s - 0.12), dur_s=0.50, amp=0.22, seed=seed)
    else:  # default subtle transition whoosh
        _add_whoosh(left, right, sr, max(0.0, start_s - 0.10), dur_s=0.55, amp=0.22, seed=seed)


def _add_perc_tick(buf_l: np.ndarray, buf_r: np.ndarray, sr: int, start_s: float, amp: float = 0.08, seed: int = 11) -> None:
    """Crisp modern trap/tabla off-beat micro-percussion tick for trendy pacing."""
    i0 = int(start_s * sr)
    n = min(int(0.055 * sr), len(buf_l) - i0)
    if n <= 0 or i0 < 0:
        return
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float32) / sr
    noise = rng.standard_normal(n).astype(np.float32)
    hp = np.diff(noise, prepend=0.0)
    env = np.exp(-t * 85.0) * amp
    buf_l[i0 : i0 + n] += hp * env * 0.90
    buf_r[i0 : i0 + n] += hp * env * 1.10


def _add_climax_riser_and_drop(
    left: np.ndarray,
    right: np.ndarray,
    sr: int,
    total_duration: float,
    seed: int,
) -> None:
    """Add a subtle trendy tension riser into the story's ~68% twist/climax moment."""
    if total_duration < 25.0:
        return
    drop_t = total_duration * 0.68
    _add_riser(left, right, sr, max(0.0, drop_t - 1.8), dur_s=1.8, amp=0.22, seed=seed + 91)
    _add_boom(left, sr, drop_t, dur_s=0.95, freq0=118.0, freq1=31.0, amp=0.40)
    _add_boom(right, sr, drop_t, dur_s=0.95, freq0=114.0, freq1=30.0, amp=0.40)


def _apply_trendy_pulse(
    mood: str,
    left: np.ndarray,
    right: np.ndarray,
    sr: int,
    total_duration: float,
    rng: random.Random,
    seed: int,
) -> None:
    """Layer a subtle modern rhythmic pulse so the BGM feels like a trendy viral Reel."""
    step = {
        "epic_war": rng.uniform(0.32, 0.39),
        "dark_mystery": rng.uniform(0.42, 0.50),
        "cosmic_synth": rng.uniform(0.38, 0.46),
        "divine_devotional": rng.uniform(0.48, 0.58),
    }.get(mood, 0.42)
    pt = 0.0
    k = 0
    while pt < total_duration - 1.2:
        progress = pt / max(1.0, total_duration)
        vol = (0.045 + 0.055 * progress) * (0.7 if mood == "divine_devotional" else 1.0)
        if k % 2 == 1:
            _add_perc_tick(left, right, sr, pt, amp=vol, seed=seed + k * 13)
        if mood in ("epic_war", "cosmic_synth") and k % 4 == 0 and pt > 2.0:
            _add_boom(left, sr, pt, dur_s=0.24, freq0=88.0, freq1=36.0, amp=0.14 + 0.08 * progress)
            _add_boom(right, sr, pt, dur_s=0.24, freq0=86.0, freq1=35.0, amp=0.14 + 0.08 * progress)
        pt += step
        k += 1


def generate_story_soundtrack(
    *,
    mood: str,
    total_duration: float,
    scene_starts: list[float],
    out_mp3: Path,
    scene_sfx: list[str] | None = None,
    sample_rate: int = 24000,
    seed: int = 77,
) -> Path:
    """Create a unique randomized story-matched stereo music & per-scene SFX bed."""
    rng = random.Random(seed)
    chosen_mood = mood if mood in VALID_MOODS else "cosmic_synth"
    root = rng.choice(ROOT_KEYS[chosen_mood])

    raga_choices = {
        "epic_war": ["bhairav", "darbari"],
        "dark_mystery": ["darbari", "bhairav"],
        "divine_devotional": ["yaman", "shivaranjani"],
        "cosmic_synth": ["yaman", "shivaranjani"],
    }[chosen_mood]
    raga_name = rng.choice(raga_choices)
    ratios = RAGA_SCALES[raga_name]
    scale_freqs = [root * 2.0 * r for r in ratios]

    n = max(sample_rate, int(math.ceil(total_duration * sample_rate)))
    t = np.arange(n, dtype=np.float32) / sample_rate
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)

    print(f"  [audio] mood={chosen_mood} | raga={raga_name} | root={root:.1f}Hz | seed={seed}")

    if chosen_mood == "epic_war":
        fifth = root * 1.498
        octave = root * 2.0
        pad_l = 0.30 * np.sin(2 * math.pi * root * t) + 0.22 * np.sin(2 * math.pi * fifth * t) + 0.12 * np.sin(2 * math.pi * octave * t)
        pad_r = 0.30 * np.sin(2 * math.pi * (root + 0.32) * t) + 0.22 * np.sin(2 * math.pi * (fifth - 0.25) * t) + 0.12 * np.sin(2 * math.pi * (octave + 0.4) * t)
        breathe = 0.76 + 0.24 * np.sin(2 * math.pi * rng.uniform(0.18, 0.30) * t)
        left += pad_l * breathe * 0.55
        right += pad_r * breathe * 0.55

        # Randomized nagara war-drum tempo & groove
        step_s = rng.uniform(1.0, 1.42)
        beat_t = 0.0
        idx = 0
        while beat_t < total_duration - 0.5:
            intensity = 0.26 + 0.22 * (beat_t / max(1.0, total_duration))
            _add_boom(left, sample_rate, beat_t, dur_s=0.45, freq0=rng.uniform(118, 134), freq1=40.0, amp=intensity)
            _add_boom(right, sample_rate, beat_t, dur_s=0.45, freq0=rng.uniform(115, 130), freq1=39.0, amp=intensity)
            if idx % 2 == 1:
                _add_boom(left, sample_rate, beat_t + step_s * 0.22, dur_s=0.26, freq0=162.0, freq1=62.0, amp=intensity * 0.62)
                _add_boom(right, sample_rate, beat_t + step_s * 0.22, dur_s=0.26, freq0=158.0, freq1=60.0, amp=intensity * 0.62)
            beat_t += step_s
            idx += 1

        # Heroic bansuri / brass accent notes in raga scale
        mt = rng.uniform(2.5, 4.0)
        while mt < total_duration - 2.5:
            _add_bansuri_note(left, right, sample_rate, mt, freq=rng.choice(scale_freqs[1:5]), dur_s=rng.uniform(1.4, 2.2), amp=0.11, seed=seed + int(mt * 10))
            mt += rng.uniform(4.2, 6.2)

    elif chosen_mood == "dark_mystery":
        minor2 = root * 1.059
        lfo = 0.68 + 0.32 * np.sin(2 * math.pi * rng.uniform(0.10, 0.18) * t)
        left += (0.36 * np.sin(2 * math.pi * root * t) + 0.20 * np.sin(2 * math.pi * root * 2.0 * t) + 0.12 * np.sin(2 * math.pi * minor2 * 2.0 * t)) * lfo * 0.60
        right += (0.36 * np.sin(2 * math.pi * (root + 0.22) * t) + 0.18 * np.sin(2 * math.pi * minor2 * 2.0 * t) + 0.08 * np.sin(2 * math.pi * root * 3.0 * t)) * lfo * 0.58

        hb_gap = rng.uniform(1.75, 2.35)
        hb = rng.uniform(0.3, 0.8)
        while hb < total_duration - 0.8:
            _add_boom(left, sample_rate, hb, dur_s=0.35, freq0=82.0, freq1=34.0, amp=0.32)
            _add_boom(right, sample_rate, hb, dur_s=0.35, freq0=80.0, freq1=34.0, amp=0.32)
            _add_boom(left, sample_rate, hb + 0.28, dur_s=0.26, freq0=68.0, freq1=31.0, amp=0.22)
            _add_boom(right, sample_rate, hb + 0.28, dur_s=0.26, freq0=66.0, freq1=31.0, amp=0.22)
            hb += hb_gap

        # Random distant eerie bells
        bt = rng.uniform(1.8, 3.5)
        while bt < total_duration - 2.0:
            _add_bell(left, right, sample_rate, bt, freq=rng.choice(scale_freqs[:4]) * 1.5, dur_s=3.4, amp=0.18)
            bt += rng.uniform(4.8, 7.5)

    elif chosen_mood == "divine_devotional":
        pa = root * 1.498
        shimmer = 0.78 + 0.22 * np.sin(2 * math.pi * rng.uniform(0.12, 0.20) * t)
        left += (0.28 * np.sin(2 * math.pi * root * t) + 0.20 * np.sin(2 * math.pi * pa * t) + 0.12 * np.sin(2 * math.pi * root * 2.0 * t)) * shimmer * 0.56
        right += (0.28 * np.sin(2 * math.pi * (root + 0.24) * t) + 0.20 * np.sin(2 * math.pi * (pa - 0.18) * t) + 0.12 * np.sin(2 * math.pi * scale_freqs[2] * t)) * shimmer * 0.54

        # Randomized poetic bansuri flute melody + ghanti chimes
        ft = rng.uniform(1.0, 2.2)
        while ft < total_duration - 2.0:
            _add_bansuri_note(left, right, sample_rate, ft, freq=rng.choice(scale_freqs), dur_s=rng.uniform(1.5, 2.6), amp=0.14, seed=seed + int(ft * 7))
            if rng.random() < 0.45:
                _add_bell(left, right, sample_rate, ft + 0.2, freq=rng.choice(scale_freqs) * 2.0, dur_s=2.6, amp=0.14)
            ft += rng.uniform(2.6, 4.1)

    else:  # cosmic_synth
        lfo_l = 0.70 + 0.30 * np.sin(2 * math.pi * rng.uniform(0.09, 0.15) * t)
        lfo_r = 0.70 + 0.30 * np.cos(2 * math.pi * rng.uniform(0.11, 0.18) * t)
        left += (0.30 * np.sin(2 * math.pi * root * t) + 0.18 * np.sin(2 * math.pi * root * 2.0 * t) + 0.14 * np.sin(2 * math.pi * root * 3.0 * t)) * lfo_l * 0.56
        right += (0.30 * np.sin(2 * math.pi * (root + 0.34) * t) + 0.18 * np.sin(2 * math.pi * scale_freqs[2] * t) + 0.14 * np.sin(2 * math.pi * scale_freqs[4] * t)) * lfo_r * 0.54

        # Randomized celestial arpeggio pings
        ct = rng.uniform(0.4, 1.2)
        arp_gap = rng.uniform(2.1, 3.2)
        while ct < total_duration - 1.5:
            _add_bell(left, right, sample_rate, ct, freq=rng.choice(scale_freqs) * rng.choice([2.0, 4.0]), dur_s=2.3, amp=0.13)
            ct += arp_gap * rng.uniform(0.85, 1.15)

    # Layer trendy modern pulse + ~68% climax tension riser/drop
    _apply_trendy_pulse(chosen_mood, left, right, sample_rate, total_duration, rng, seed)
    _add_climax_riser_and_drop(left, right, sample_rate, total_duration, seed)

    # Layer story-based per-scene SFX cues!
    fallback_cues = {
        "epic_war": ("boom", "whoosh", "shankh", "thunder", "riser"),
        "dark_mystery": ("heartbeat", "thunder", "bell", "riser", "whoosh"),
        "divine_devotional": ("shankh", "bell", "sparkle", "whoosh"),
        "cosmic_synth": ("boom", "sparkle", "riser", "whoosh", "bell"),
    }[chosen_mood]

    for j, st in enumerate(scene_starts):
        req = scene_sfx[j] if scene_sfx and j < len(scene_sfx) else ""
        cue = req.strip().lower() if req and req.strip().lower() in VALID_SFX_CUES else rng.choice(fallback_cues)
        _apply_scene_sfx(
            cue=cue,
            left=left,
            right=right,
            sr=sample_rate,
            start_s=st,
            root=root,
            scale_freqs=scale_freqs,
            seed=seed + j * 17,
            is_hook=(j == 0),
        )

    # Smooth global fade-in / fade-out
    fi = min(int(0.8 * sample_rate), n)
    fo = min(int(1.6 * sample_rate), n)
    left[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
    right[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
    left[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)
    right[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)

    return _write_wav_and_encode_mp3(left, right, sample_rate, out_mp3)
